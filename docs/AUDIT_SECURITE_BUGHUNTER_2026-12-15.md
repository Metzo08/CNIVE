# Rapport d'Audit de Securite Boite Blanche (`claude-bughunter`) — CNIVE (Pikine / Fondation Nous Cims)

**Date** : 15 decembre 2026  
**Auditeurs** : Ibrahima Ba (`sene-security`) & Mamadou Diouf (`sene-pentest-redteam`)  
**Enjeu majeur** : Protection renforcee des donnees personnelles de mineurs vulnerables (Loi CDP 2008-12 Senegal & RGPD UE).

---

## Points deja solides sur CNIVE
- Documentation Swagger/OpenAPI desactivee en production (`docs_url=None`, `redoc_url=None`, `openapi_url=None`).
- `POST /auth/register` protege par `require_admin`, `POST /auth/login` limite a `10/minute`, MFA TOTP securise par `get_current_user` + verification stricte de propriete.
- Scan QR public d'urgence (`/cards/scan-data/{pupil_id}`) deja concu en minimisation de donnees (nom masque, aucune vulnerabilite ni adresse exposee sans jeton).

## Failles identifiees et corrigees

| # | Severite | Faille identifiee | Emplacement | Correctif applique |
|---|---|---|---|---|
| 1 | **CRITIQUE** | **Uploads, suppressions et documents confidentiels sans authentification + Path Traversal** : `DELETE /uploads/photo/{filename}`, `POST /uploads/document` et `GET /uploads/documents/{filename}` etaient accessibles sans jeton, sans controle de magic bytes et sans confinement de chemin (`../`). | `backend/app/routers/uploads.py` | Authentification obligatoire (`get_current_user`) sur `DELETE /photo`, `POST /document` et `GET /documents`, confinement strict `_safe_contained_path()` (anti path-traversal), verification binaire `_detect_document_magic()` (PDF/JPEG/PNG/WebP/GIF) et assainissement de `document_type`. |
| 2 | **CRITIQUE** | **Toutes les 7 routes d'alertes de vulnerabilite d'enfants sans authentification** (`GET/POST/DELETE /alerts/*`). | `backend/app/routers/alerts.py` | Ajout de `Depends(get_current_user)` sur l'ensemble des 7 routes d'alertes. |
| 3 | **CRITIQUE** | **Interventions sociales et journaux de suivi d'enfants accessibles/modifiables sans authentification** (`GET /stats`, `GET /{id}`, `POST/GET /{id}/log(s)`). | `backend/app/routers/interventions.py` | Ajout de `Depends(get_current_user)` sur les 4 routes exposees. |
| 4 | **HAUTE** | **Journaux d'audit securite & adresses IP utilisateurs accessibles sans authentification** (`GET /audit/user/{user_id}`, `GET /audit/stats`, `GET /audit/actions`). | `backend/app/routers/audit.py` | Ajout de `Depends(require_admin)` sur `/user/{user_id}` et `/stats`, et `Depends(get_current_user)` sur `/actions`. |
| 5 | **HAUTE** | **Seed public des ecoles pilotes + statistiques sante exposees** (`GET/POST /schools/seed/pilot-schools`, `GET /schools/{id}`, `GET /health-records/stats`). | `backend/app/routers/schools.py`, `backend/app/routers/health.py` | `Depends(require_admin)` sur le seed des ecoles pilotes, et `Depends(get_current_user)` sur `GET /schools/{id}` et `GET /health-records/stats`. |
| 6 | **MOYENNE** | **En-tetes HTTP de securite manquants** sur l'API FastAPI. | `backend/main.py` | Middleware HTTP ajoutant `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy` et `Strict-Transport-Security` (HSTS). |

---
PROJET: CNIVE
PHASE: qualite-securite
AGENT: sene-security / sene-pentest-redteam
STATUT: TERMINE
