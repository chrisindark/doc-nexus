---
name: add-route
description: Guide for adding or updating FastAPI routes, controllers, schemas, and dependency injection in doc-nexus.
---

# Adding API Routes & Controllers

All API endpoints follow FastAPI dependency injection and strict tenant isolation via `X-Tenant-ID`.

## 1. Controller & Schema Workflow
1. **Define Request/Response Schemas**:
   - Location: `app/schemas/<feature>.py`.
   - Use Pydantic v2 `BaseModel`. For multipart/form-data endpoints (like ingest), implement `@classmethod as_form(...)`.
2. **Implement Controller**:
   - Location: `app/api/v1/<feature>_controller.py`.
   - Inject dependencies from `app/api/dependencies.py`:
     - `tenant_id: str = Depends(get_tenant_id)` (mandatory for all tenant endpoints).
     - `product_id: Optional[str] = Depends(get_product_id)`.
     - Injected service instances (e.g., `Depends(get_ingest_service)`).
3. **Register Router**:
   - Mount in `app/main.py` under `settings.API_V1_PREFIX`:
     ```python
     app.include_router(new_controller.router, prefix=settings.API_V1_PREFIX, tags=["Feature"])
     ```

## 2. Invariants
- **Strict Tenant Scoping**: Never allow an endpoint to execute database or vector queries without scoping by `tenant_id`.
- **Status Codes**: Follow REST semantics (`200 OK`, `202 Accepted` for async jobs, `204 No Content` for deletes, `400 Bad Request` on missing tenant header, `404 Not Found`).

## 3. Verification
Add test coverage in `tests/` verifying both happy path and cross-tenant isolation:
```bash
poetry run pytest tests/test_api_isolation.py -v
```
