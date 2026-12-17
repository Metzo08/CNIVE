"""
Migration PostgreSQL & Promotion 2025 -> 2026 (Idempotente)
1. Rend pupils.birth_date nullable et ajoute pupils.has_birth_certificate (defaut TRUE)
2. Promeut les classes 2025 -> 2026 UNIQUEMENT pour EDEN_SALIF_B et ECOPN_FASS2
   (laisse SAMSAM intacte car deja en classes 2026).
"""
import os
import sys
from sqlalchemy import text, func

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from database import engine, SessionLocal
from app.models import models

PROMOTE_CODES = ["EDEN_SALIF_B", "ECOPN_FASS2"]
PROMOTION_MAP = [
    ("CM1", "CM2"),
    ("CE2", "CM1"),
    ("CE1", "CE2"),
    ("CP", "CE1"),
    ("CI", "CP"),
]


def print_grades(db, label: str):
    print(f"\n--- {label} ---")
    for s in db.query(models.School).order_by(models.School.code).all():
        total = db.query(models.Pupil).filter(models.Pupil.school_id == s.id).count()
        grades = (
            db.query(models.Pupil.grade, func.count(models.Pupil.id))
            .filter(models.Pupil.school_id == s.id)
            .group_by(models.Pupil.grade)
            .all()
        )
        print(f"  {s.code} ({s.name}) -> {total} eleves | {dict(grades)}")


def run():
    # 1. Schema migration
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE pupils ALTER COLUMN birth_date DROP NOT NULL;"))
        conn.execute(
            text(
                "ALTER TABLE pupils ADD COLUMN IF NOT EXISTS has_birth_certificate BOOLEAN NOT NULL DEFAULT TRUE;"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_pupils_has_birth_certificate ON pupils (has_birth_certificate);"
            )
        )
        # Synchroniser cnive_id_seq si elle existe pour eviter toute collision
        conn.execute(
            text(
                """
                DO $$
                DECLARE
                    max_num BIGINT;
                BEGIN
                    IF EXISTS (SELECT 1 FROM pg_class WHERE relname = 'cnive_id_seq') THEN
                        SELECT COALESCE(MAX(CAST(substring(cnive_id FROM '([0-9]+)$') AS BIGINT)), 0)
                        INTO max_num
                        FROM pupils
                        WHERE cnive_id ~ '-[0-9]+$';
                        PERFORM setval('cnive_id_seq', GREATEST(max_num, (SELECT COUNT(*) FROM pupils), 1));
                    END IF;
                END $$;
                """
            )
        )
    print("[OK] Schema PostgreSQL et sequence cnive_id_seq mis a jour.")

    # 2. Idempotent grade promotion for EDEN_SALIF_B & ECOPN_FASS2
    db = SessionLocal()
    try:
        print_grades(db, "AVANT PROMOTION")

        for code in PROMOTE_CODES:
            school = db.query(models.School).filter(models.School.code == code).first()
            if not school:
                print(f"[WARN] Ecole {code} introuvable, ignoree.")
                continue

            existing_cm2 = (
                db.query(models.Pupil)
                .filter(
                    models.Pupil.school_id == school.id,
                    models.Pupil.grade.ilike("CM2%"),
                )
                .count()
            )
            if existing_cm2 > 0:
                print(f"[SKIP] {code} contient deja {existing_cm2} eleves en CM2 (deja promue).")
                continue

            moved_summary = {}
            for src, dst in PROMOTION_MAP:
                n = (
                    db.query(models.Pupil)
                    .filter(
                        models.Pupil.school_id == school.id,
                        models.Pupil.grade == src,
                    )
                    .update({models.Pupil.grade: dst}, synchronize_session=False)
                )
                moved_summary[f"{src}->{dst}"] = n
            db.commit()
            print(f"[OK] {code} promue (2025 -> 2026) : {moved_summary}")

        print_grades(db, "APRES PROMOTION")
    except Exception as exc:
        db.rollback()
        print(f"[ERROR] Echec migration/promotion : {exc}")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    run()
