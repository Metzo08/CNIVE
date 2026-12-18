# -*- coding: utf-8 -*-
"""
Pipeline OCR Vision & Matching des 381 photos d'ardoises - Ecole Sam Sam (Pies Kalasans) 2026
1. Charge les 402 eleves de SAMSAM depuis PostgreSQL
2. Lit chaque ardoise via OpenRouter Vision (google/gemini-2.5-flash, fallback flash-lite)
3. Resout les correspondances intra-classe (Passe 1) puis inter-classes (Passe 2) + conflits 1-a-1
4. Genere les images WebP optimisees dans backend/uploads/photos/ et met a jour pupils.photo_url
5. Exporte RAPPORT_SAMSAM_PHOTOS_2026.md et RAPPORT_SAMSAM_PHOTOS_2026.xlsx (4 onglets)
"""
import base64
import difflib
import io
import json
import os
import re
import sys
import time
import unicodedata
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional

import httpx
import openpyxl
from dotenv import load_dotenv, dotenv_values
from openpyxl.styles import Alignment, Font, PatternFill
from PIL import Image, ImageOps

BACKEND_DIR = r"C:\Users\hp\Downloads\CNIVE\backend"
DOCS_DIR = r"C:\Users\hp\Downloads\CNIVE\docs"
ZIP_PATH = r"C:\Users\hp\Downloads\wetransfer_photos-eleves-ecole-pies-kalasans_2026-11-12_0953.zip"
CHECKPOINT_PATH = os.path.join(BACKEND_DIR, "samsam_ocr_checkpoint.json")
PHOTOS_OUT_DIR = os.path.join(BACKEND_DIR, "uploads", "photos")

load_dotenv(os.path.join(BACKEND_DIR, ".env"))
sys.path.insert(0, BACKEND_DIR)
os.chdir(BACKEND_DIR)

from database import SessionLocal
from app.models import models

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
_MUTUALIS_ENV = dotenv_values(r"C:\Users\hp\Downloads\MUTUALIS DAKAR\backend\.env") if os.path.exists(r"C:\Users\hp\Downloads\MUTUALIS DAKAR\backend\.env") else {}
NVIDIA_API_KEY = (os.getenv("NVIDIA_API_KEY") or _MUTUALIS_ENV.get("NVIDIA_API_KEY") or "").strip()

FOLDER_TO_GRADE = {
    "PHOTOS CLASSE CI": "CI",
    "CP": "CP",
    "PHOTOS CLASSE CE1": "CE1",
    "PHOTOS CLASSE CE2": "CE2",
    "CM1A": "CM1 A",
    "PHOTOS CLASSE CM1B": "CM1 B",
    "CM2A": "CM2 A",
    "CM2B": "CM2 B",
}

CONF_RANK = {"high": 3, "medium": 2, "low": 1, "none": 0}


def strip_accents_lower(s: str) -> str:
    s = unicodedata.normalize("NFD", str(s or ""))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = re.sub(r"[^a-z0-9\s]", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def clean_json_text(raw: str) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    raw = raw.strip()
    try:
        return json.loads(raw)
    except Exception:
        pass
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    s = raw.find("{")
    e = raw.rfind("}")
    if s != -1 and e > s:
        try:
            return json.loads(raw[s : e + 1])
        except Exception:
            pass
    return None


def image_bytes_to_vision_b64(img_bytes: bytes, max_dim: int = 900) -> str:
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(img_bytes))).convert("RGB")
    im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=82)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def call_openrouter_vision(img_b64: str, grade: str, candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    cand_lines = "\n".join(
        f"[{idx}] {c['first_name']} {c['last_name']}" for idx, c in enumerate(candidates)
    )
    prompt = (
        f"Look closely at the handwritten chalk slate held by this Senegalese school pupil (folder grade: {grade}).\n"
        "Read the full name (Prénom + Nom) and any class written on the slate.\n"
        f"Below is the exact list of registered pupils in class {grade}:\n"
        f"{cand_lines}\n\n"
        "Match the slate ONLY to the pupil whose first name and last name clearly correspond "
        "(tolerate minor handwriting variations, chalk smudges, missing accents, or phonetic spelling like Ou/O, C/K, Di/Dj, Seck/Sek, Ndongo/N'Dongo).\n"
        "If the slate belongs to an unlisted child, is illegible, or does not clearly match anyone in the list, return matched_index: null.\n"
        "Return STRICT JSON only:\n"
        '{"matched_index": <integer or null>, "raw_slate_text": "<exact text on slate>", "confidence": "high"|"medium"|"low", "reason": "<short reason>"}'
    )

    attempts = []
    if OPENROUTER_API_KEY:
        attempts.append(("https://openrouter.ai/api/v1/chat/completions", OPENROUTER_API_KEY, "nvidia/nemotron-3.5-super-vl:free", {"effort": "none"}))
    if NVIDIA_API_KEY:
        attempts.append(("https://integrate.api.nvidia.com/v1/chat/completions", NVIDIA_API_KEY, "nvidia/nemotron-3.5-super-vl-120b-a12b", {"effort": "none"}))
        attempts.append(("https://integrate.api.nvidia.com/v1/chat/completions", NVIDIA_API_KEY, "google/gemma-3-12b-it", None))
    if OPENROUTER_API_KEY:
        attempts.append(("https://openrouter.ai/api/v1/chat/completions", OPENROUTER_API_KEY, "nvidia/nemotron-3.5-super-vl:free", {"effort": "none"}))

    last_err = ""
    for attempt_idx, (endpoint, api_key, mdl, reasoning_cfg) in enumerate(attempts):
        try:
            body: Dict[str, Any] = {
                "model": mdl,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"},
                            },
                        ],
                    }
                ],
                "temperature": 0,
                "max_tokens": 220,
            }
            if reasoning_cfg is not None:
                body["reasoning"] = reasoning_cfg
            with httpx.Client(timeout=40.0) as client:
                r = client.post(
                    endpoint,
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
            if r.status_code == 200:
                msg = r.json()["choices"][0]["message"]
                content = msg.get("content") or msg.get("reasoning") or ""
                parsed = clean_json_text(content)
                if parsed is not None:
                    return parsed
                last_err = f"Invalid JSON ({mdl}): {str(content)[:120]}"
            else:
                last_err = f"HTTP {r.status_code} ({mdl}): {r.text[:150]}"
        except Exception as exc:
            last_err = f"{mdl}: {exc}"
        time.sleep(1.5 * (attempt_idx + 1))

    return {
        "matched_index": None,
        "raw_slate_text": "",
        "confidence": "low",
        "reason": f"API error: {last_err}",
    }


def load_samsam_pupils():
    db = SessionLocal()
    try:
        school = db.query(models.School).filter(models.School.code == "SAMSAM").first()
        if not school:
            raise RuntimeError("Ecole SAMSAM introuvable en base.")
        pupils = (
            db.query(models.Pupil)
            .filter(models.Pupil.school_id == school.id)
            .order_by(models.Pupil.grade, models.Pupil.last_name, models.Pupil.first_name)
            .all()
        )
        by_grade: Dict[str, List[Dict[str, Any]]] = {}
        all_pupils: Dict[str, Dict[str, Any]] = {}
        for p in pupils:
            g = (p.grade or "N/A").strip()
            rec = {
                "id": str(p.id),
                "cnive_id": p.cnive_id,
                "first_name": p.first_name,
                "last_name": p.last_name,
                "grade": g,
                "norm_full": strip_accents_lower(f"{p.first_name} {p.last_name}"),
                "norm_rev": strip_accents_lower(f"{p.last_name} {p.first_name}"),
            }
            by_grade.setdefault(g, []).append(rec)
            all_pupils[rec["id"]] = rec
        return school, by_grade, all_pupils
    finally:
        db.close()


def extract_zip_entries():
    entries_by_grade: Dict[str, List[str]] = {}
    with zipfile.ZipFile(ZIP_PATH, "r") as z:
        for name in sorted(z.namelist()):
            if name.endswith("/") or not name.lower().endswith((".jpg", ".jpeg", ".png")):
                continue
            parts = name.split("/")
            folder = parts[1] if len(parts) > 1 else ""
            grade = FOLDER_TO_GRADE.get(folder)
            if grade:
                entries_by_grade.setdefault(grade, []).append(name)
    return entries_by_grade


def load_checkpoint() -> Dict[str, Any]:
    if os.path.exists(CHECKPOINT_PATH):
        with open(CHECKPOINT_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"pass1": {}, "pass2": {}}


def save_checkpoint(data: Dict[str, Any]):
    with open(CHECKPOINT_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def run_pass1(entries_by_grade, by_grade, cp):
    pass1 = cp.setdefault("pass1", {})

    def process_one(zip_name: str, grade: str, candidates: List[Dict[str, Any]]):
        with zipfile.ZipFile(ZIP_PATH, "r") as z:
            raw_bytes = z.read(zip_name)
        b64 = image_bytes_to_vision_b64(raw_bytes)
        res = call_openrouter_vision(b64, grade, candidates)
        idx = res.get("matched_index")
        matched_pupil = None
        if isinstance(idx, int) and 0 <= idx < len(candidates):
            matched_pupil = candidates[idx]
        return {
            "zip_name": zip_name,
            "folder_grade": grade,
            "raw_slate_text": str(res.get("raw_slate_text") or "").strip(),
            "confidence": str(res.get("confidence") or "low").lower(),
            "reason": str(res.get("reason") or ""),
            "matched_pupil_id": matched_pupil["id"] if matched_pupil else None,
            "matched_cnive_id": matched_pupil["cnive_id"] if matched_pupil else None,
            "matched_name": f"{matched_pupil['first_name']} {matched_pupil['last_name']}" if matched_pupil else None,
            "matched_grade": matched_pupil["grade"] if matched_pupil else None,
        }

    for grade in sorted(entries_by_grade.keys()):
        zip_list = entries_by_grade[grade]
        candidates = by_grade.get(grade, [])
        todo = [zn for zn in zip_list if zn not in pass1]
        print(f"[Pass 1] Classe {grade}: {len(zip_list)} photos ({len(todo)} a analyser, {len(candidates)} eleves en base)", flush=True)
        if not todo:
            continue
        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = {ex.submit(process_one, zn, grade, candidates): zn for zn in todo}
            done_cnt = 0
            for fut in as_completed(futs):
                zn = futs[fut]
                item = fut.result()
                pass1[zn] = item
                done_cnt += 1
                if done_cnt % 10 == 0 or done_cnt == len(todo):
                    save_checkpoint(cp)
                    print(f"  -> {grade}: {done_cnt}/{len(todo)}", flush=True)
        save_checkpoint(cp)


def fuzzy_top_candidates(raw_slate: str, remaining_pupils: List[Dict[str, Any]], top_k: int = 20) -> List[Dict[str, Any]]:
    norm = strip_accents_lower(raw_slate)
    # Remove class tokens from slate string for better name matching
    norm_clean = re.sub(r"\b(classe|ci|cp|ce1|ce2|cm1|cm2|cm1a|cm1b|cm2a|cm2b|kalasans)\b", " ", norm)
    norm_clean = re.sub(r"\s+", " ", norm_clean).strip()
    if not norm_clean:
        return []
    scored = []
    for p in remaining_pupils:
        s1 = difflib.SequenceMatcher(None, norm_clean, p["norm_full"]).ratio()
        s2 = difflib.SequenceMatcher(None, norm_clean, p["norm_rev"]).ratio()
        sc = max(s1, s2)
        scored.append((sc, p))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [x[1] for x in scored[:top_k] if x[0] >= 0.40]


def resolve_and_pass2(by_grade, all_pupils, cp):
    pass1 = cp.get("pass1", {})
    pass2 = cp.setdefault("pass2", {})

    # Determine already claimed high/medium matches from pass1
    claimed_by_pupil: Dict[str, List[Dict[str, Any]]] = {}
    for zn, rec in pass1.items():
        pid = rec.get("matched_pupil_id")
        conf = rec.get("confidence", "low")
        if pid and conf in ("high", "medium"):
            claimed_by_pupil.setdefault(pid, []).append(rec)

    matched_pids = set(claimed_by_pupil.keys())
    remaining = [p for pid, p in all_pupils.items() if pid not in matched_pids]

    # Photos needing Pass 2: unmatched in Pass 1 or low confidence in Pass 1
    need_p2 = []
    for zn, rec in pass1.items():
        pid = rec.get("matched_pupil_id")
        conf = rec.get("confidence", "low")
        if not pid or conf == "low":
            need_p2.append(rec)

    print(f"[Pass 2] Rattrapage inter-classes pour {len(need_p2)} photos sur {len(remaining)} eleves sans photo...", flush=True)
    for rec in need_p2:
        zn = rec["zip_name"]
        if zn in pass2:
            continue
        raw_text = rec.get("raw_slate_text", "")
        cands = fuzzy_top_candidates(raw_text, remaining, top_k=18)
        if not cands:
            pass2[zn] = {**rec, "matched_pupil_id": None, "confidence": "none", "reason": "Aucun candidat proche inter-classe"}
            continue
        with zipfile.ZipFile(ZIP_PATH, "r") as z:
            raw_bytes = z.read(zn)
        b64 = image_bytes_to_vision_b64(raw_bytes)
        res = call_openrouter_vision(b64, "Inter-classes SAMSAM", cands)
        idx = res.get("matched_index")
        mp = cands[idx] if isinstance(idx, int) and 0 <= idx < len(cands) else None
        pass2[zn] = {
            "zip_name": zn,
            "folder_grade": rec["folder_grade"],
            "raw_slate_text": str(res.get("raw_slate_text") or raw_text).strip(),
            "confidence": str(res.get("confidence") or "low").lower(),
            "reason": f"[Pass2] {res.get('reason') or ''}",
            "matched_pupil_id": mp["id"] if mp else None,
            "matched_cnive_id": mp["cnive_id"] if mp else None,
            "matched_name": f"{mp['first_name']} {mp['last_name']}" if mp else None,
            "matched_grade": mp["grade"] if mp else None,
        }
    save_checkpoint(cp)

    # Combine Pass 1 & Pass 2 and resolve 1-to-1 conflicts
    combined: Dict[str, Dict[str, Any]] = {}
    for zn, rec in pass1.items():
        if zn in pass2 and pass2[zn].get("matched_pupil_id") and CONF_RANK.get(pass2[zn].get("confidence", "low"), 0) >= 2:
            combined[zn] = pass2[zn]
        else:
            combined[zn] = rec

    by_pupil: Dict[str, List[Dict[str, Any]]] = {}
    unmatched_photos: List[Dict[str, Any]] = []
    for zn, rec in combined.items():
        pid = rec.get("matched_pupil_id")
        conf = rec.get("confidence", "low")
        if pid and conf in ("high", "medium"):
            by_pupil.setdefault(pid, []).append(rec)
        else:
            unmatched_photos.append(rec)

    final_matches: Dict[str, Dict[str, Any]] = {}
    duplicate_photos: List[Dict[str, Any]] = []
    for pid, recs in by_pupil.items():
        recs_sorted = sorted(
            recs,
            key=lambda r: (
                CONF_RANK.get(r.get("confidence", "low"), 0),
                1 if r.get("matched_grade") == r.get("folder_grade") else 0,
            ),
            reverse=True,
        )
        final_matches[pid] = recs_sorted[0]
        for extra in recs_sorted[1:]:
            duplicate_photos.append(extra)

    return final_matches, unmatched_photos, duplicate_photos


def save_webp_and_update_db(final_matches: Dict[str, Dict[str, Any]]):
    os.makedirs(PHOTOS_OUT_DIR, exist_ok=True)
    db = SessionLocal()
    updated = 0
    try:
        with zipfile.ZipFile(ZIP_PATH, "r") as z:
            for pid, rec in final_matches.items():
                pupil = db.query(models.Pupil).filter(models.Pupil.id == pid).first()
                if not pupil:
                    continue
                safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", pupil.cnive_id)
                filename = f"samsam_{safe_id}.webp"
                out_path = os.path.join(PHOTOS_OUT_DIR, filename)

                raw_bytes = z.read(rec["zip_name"])
                im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_bytes)))
                if im.mode in ("RGBA", "P"):
                    im = im.convert("RGB")
                im.thumbnail((800, 800), Image.Resampling.LANCZOS)
                im.save(out_path, format="WEBP", quality=82, method=6)

                photo_url = f"/uploads/photos/{filename}"
                pupil.photo_url = photo_url
                rec["photo_url"] = photo_url
                updated += 1
        db.commit()
    finally:
        db.close()
    print(f"[DB] {updated} photos WebP enregistrees et reliees dans PostgreSQL.", flush=True)
    return updated


def generate_reports(by_grade, all_pupils, entries_by_grade, final_matches, unmatched_photos, duplicate_photos):
    os.makedirs(DOCS_DIR, exist_ok=True)
    missing_pupils = [p for pid, p in all_pupils.items() if pid not in final_matches]

    grades_order = ["CI", "CP", "CE1", "CE2", "CM1 A", "CM1 B", "CM2 A", "CM2 B"]
    summary_rows = []
    for g in grades_order:
        db_cnt = len(by_grade.get(g, []))
        zip_cnt = len(entries_by_grade.get(g, []))
        matched_cnt = sum(1 for pid, rec in final_matches.items() if all_pupils[pid]["grade"] == g)
        miss_cnt = sum(1 for p in missing_pupils if p["grade"] == g)
        extra_cnt = sum(1 for u in unmatched_photos if u["folder_grade"] == g)
        dup_cnt = sum(1 for d in duplicate_photos if d["folder_grade"] == g)
        summary_rows.append((g, db_cnt, zip_cnt, matched_cnt, miss_cnt, extra_cnt, dup_cnt))

    # 1. Markdown report
    md_path = os.path.join(DOCS_DIR, "RAPPORT_SAMSAM_PHOTOS_2026.md")
    lines = [
        "# Rapport OCR & Association Photos - École Sam Sam (Pies Kalasans) 2026",
        "",
        f"- **Élèves en base (`SAMSAM`)** : {len(all_pupils)}",
        f"- **Photos analysées dans l'archive** : {sum(len(v) for v in entries_by_grade.values())}",
        f"- **Photos associées et enregistrées dans CNIVE** : **{len(final_matches)}**",
        f"- **Élèves en base sans photo associée** : **{len(missing_pupils)}**",
        f"- **Photos non présentes en base (nouveaux / ardoises à vérifier)** : **{len(unmatched_photos)}**",
        f"- **Photos en double (même élève photographié 2 fois)** : **{len(duplicate_photos)}**",
        "",
        "## Récapitulatif par classe",
        "",
        "| Classe | Base DB | Photos ZIP | Associées | Élèves sans photo | Photos en plus | Doublons |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for g, db_c, z_c, m_c, mi_c, ex_c, d_c in summary_rows:
        lines.append(f"| {g} | {db_c} | {z_c} | {m_c} | {mi_c} | {ex_c} | {d_c} |")
    lines.append(
        f"| **TOTAL** | **{len(all_pupils)}** | **{sum(len(v) for v in entries_by_grade.values())}** | "
        f"**{len(final_matches)}** | **{len(missing_pupils)}** | **{len(unmatched_photos)}** | **{len(duplicate_photos)}** |"
    )

    lines.extend(["", "## Photos non trouvées en base (à enrôler / vérifier)", "", "| Classe dossier | Fichier ZIP | Texte lu sur l'ardoise | Motif |", "|---|---|---|---|"])
    for u in sorted(unmatched_photos, key=lambda x: (x["folder_grade"], x["zip_name"])):
        lines.append(f"| {u['folder_grade']} | {os.path.basename(u['zip_name'])} | {u.get('raw_slate_text', '')} | {u.get('reason', '')} |")

    lines.extend(["", "## Élèves en base sans photo associée", "", "| Classe | Identifiant CNIVE | Prénom | Nom |", "|---|---|---|---|"])
    for mp in sorted(missing_pupils, key=lambda x: (x["grade"], x["last_name"], x["first_name"])):
        lines.append(f"| {mp['grade']} | {mp['cnive_id']} | {mp['first_name']} | {mp['last_name']} |")

    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    # 2. Excel report (4 tabs)
    xlsx_path = os.path.join(DOCS_DIR, "RAPPORT_SAMSAM_PHOTOS_2026.xlsx")
    wb = openpyxl.Workbook()

    def style_header(ws, cols):
        fill = PatternFill("solid", fgColor="1E293B")
        font = Font(color="FFFFFF", bold=True)
        for ci, title in enumerate(cols, 1):
            c = ws.cell(row=1, column=ci, value=title)
            c.fill = fill
            c.font = font
            c.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 24

    # Tab 1: Resume_par_classe
    ws1 = wb.active
    ws1.title = "Resume_par_classe"
    style_header(ws1, ["Classe", "Base_DB", "Photos_ZIP", "Photos_associees", "Eleves_sans_photo", "Photos_en_plus", "Doublons"])
    for r_i, row_vals in enumerate(summary_rows, 2):
        for c_i, val in enumerate(row_vals, 1):
            ws1.cell(row=r_i, column=c_i, value=val)
    tot_r = len(summary_rows) + 2
    ws1.cell(row=tot_r, column=1, value="TOTAL").font = Font(bold=True)
    for col_idx, col_let in [(2, "B"), (3, "C"), (4, "D"), (5, "E"), (6, "F"), (7, "G")]:
        c = ws1.cell(row=tot_r, column=col_idx, value=f"=SUM({col_let}2:{col_let}{tot_r-1})")
        c.font = Font(bold=True)

    # Tab 2: Photos_associees
    ws2 = wb.create_sheet("Photos_associees")
    style_header(ws2, ["Classe_DB", "Classe_Dossier", "CNIVE_ID", "Prenom", "Nom", "Fichier_ZIP", "Texte_Ardoise", "Confiance", "Photo_URL"])
    for r_i, (pid, rec) in enumerate(
        sorted(final_matches.items(), key=lambda kv: (all_pupils[kv[0]]["grade"], all_pupils[kv[0]]["last_name"])),
        2,
    ):
        p = all_pupils[pid]
        vals = [p["grade"], rec["folder_grade"], p["cnive_id"], p["first_name"], p["last_name"], os.path.basename(rec["zip_name"]), rec.get("raw_slate_text", ""), rec.get("confidence", ""), rec.get("photo_url", "")]
        for c_i, v in enumerate(vals, 1):
            ws2.cell(row=r_i, column=c_i, value=v)

    # Tab 3: Eleves_manquants_photo
    ws3 = wb.create_sheet("Eleves_manquants_photo")
    style_header(ws3, ["Classe", "CNIVE_ID", "Prenom", "Nom"])
    for r_i, mp in enumerate(sorted(missing_pupils, key=lambda x: (x["grade"], x["last_name"])), 2):
        for c_i, v in enumerate([mp["grade"], mp["cnive_id"], mp["first_name"], mp["last_name"]], 1):
            ws3.cell(row=r_i, column=c_i, value=v)

    # Tab 4: Photos_en_plus_a_enroler
    ws4 = wb.create_sheet("Photos_en_plus_a_enroler")
    style_header(ws4, ["Classe_Dossier", "Fichier_ZIP", "Chemin_Complet_ZIP", "Texte_Ardoise_Lu", "Confiance", "Motif"])
    for r_i, u in enumerate(sorted(unmatched_photos, key=lambda x: (x["folder_grade"], x["zip_name"])), 2):
        vals = [u["folder_grade"], os.path.basename(u["zip_name"]), u["zip_name"], u.get("raw_slate_text", ""), u.get("confidence", ""), u.get("reason", "")]
        for c_i, v in enumerate(vals, 1):
            ws4.cell(row=r_i, column=c_i, value=v)

    for ws in [ws1, ws2, ws3, ws4]:
        for col in ws.columns:
            max_len = max((len(str(cell.value or "")) for cell in col), default=10)
            ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 4, 14), 48)

    wb.save(xlsx_path)
    print(f"[REPORTS] Saved {md_path} and {xlsx_path}", flush=True)


def main():
    if not OPENROUTER_API_KEY:
        raise RuntimeError("OPENROUTER_API_KEY absente dans backend/.env")
    _, by_grade, all_pupils = load_samsam_pupils()
    entries_by_grade = extract_zip_entries()
    cp = load_checkpoint()
    run_pass1(entries_by_grade, by_grade, cp)
    final_matches, unmatched_photos, duplicate_photos = resolve_and_pass2(by_grade, all_pupils, cp)
    save_webp_and_update_db(final_matches)
    generate_reports(by_grade, all_pupils, entries_by_grade, final_matches, unmatched_photos, duplicate_photos)
    print(
        f"SAMSAM_PIPELINE_DONE | matched={len(final_matches)} | missing_pupils={len(all_pupils)-len(final_matches)} "
        f"| extra_photos={len(unmatched_photos)} | duplicates={len(duplicate_photos)}",
        flush=True,
    )


if __name__ == "__main__":
    main()
