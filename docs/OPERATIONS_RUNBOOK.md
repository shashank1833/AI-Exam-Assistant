# Operations Runbook — Backup, Recovery & Rollback

## 1. Database Backup & Recovery

### Online Backup (SQLite WAL-safe)
```powershell
cd backend
.venv\Scripts\python.exe scripts/backup_db.py backup --db data/exam_assistant.db --out backups/
```

> **Important:** Also back up `FERNET_KEY` (or `secrets/fernet.key`) separately in your secret manager. Encrypted `reference_answer` and `answer_text` columns require the matching Fernet key to decrypt.

### Restore from Backup
1. Stop the backend service.
2. Restore the snapshot:
   ```powershell
   cd backend
   .venv\Scripts\python.exe scripts/backup_db.py restore --backup backups/<file>.db --db data/exam_assistant.db
   ```
3. Start the backend and verify `GET /api/health` returns `{"status": "ok", "database": "connected"}`.

---

## 2. Schema Migrations & Rollback

- Check current migration state:
  ```powershell
  cd backend
  .venv\Scripts\python.exe -m app.db.migrations status
  ```
- Apply pending migrations:
  ```powershell
  .venv\Scripts\python.exe -m app.db.migrations upgrade
  ```
- Roll back to a previous schema version:
  ```powershell
  .venv\Scripts\python.exe -m app.db.migrations downgrade --target <version>
  ```

---

## 3. Application Release Rollback Strategy

1. **Before deploying:** Take an online DB backup (`backup_db.py backup`) and tag the current Docker image / Git commit.
2. **Rollback application:**
   - Git: `git revert <bad-commit>` or `git checkout <previous-tag>` and redeploy (`docker compose up -d --build`).
   - Docker: re-point image tag to the previous known-good digest and restart containers.
3. **Rollback schema (if migration was applied):** Run `python -m app.db.migrations downgrade --target <prev>` or restore the pre-deploy DB backup.
4. **Verify:** Check `GET /api/health` (`status: ok`, `database: connected`) and `GET /api/metrics` (admin).
