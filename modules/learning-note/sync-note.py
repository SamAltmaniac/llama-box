"""Install the parent's "Weekly Note" model into Open WebUI's database.

Runs before every Open WebUI start (ExecStartPre), like sync-maths.py, through
Open WebUI's own database layer, never blocking the web UI (the unit runs it
with "-", failures are logged and swallowed).

  - writes note-pipe.py as an active "pipe" function, owned by the admin
  - registers its model with NO access grants: only admins can see it, so a
    child's account never lists it
  - pins it in admin accounts' sidebars, after what is pinned there already
"""

import asyncio
import os
import sys
from pathlib import Path


def log(msg):
    print(f"learning-note-sync: {msg}", flush=True)


async def main():
    db = os.path.join(os.environ.get("DATA_DIR", "."), "webui.db")
    if not os.path.exists(db):
        log("no database yet; the Weekly Note is added after the first sign-up and a restart")
        return

    from open_webui.models.functions import FunctionForm, FunctionMeta, Functions
    from open_webui.models.models import ModelForm, ModelMeta, ModelParams, Models
    from open_webui.models.users import Users

    admin = await Users.get_super_admin_user()
    if admin is None:
        log("no admin account yet; skipped")
        return

    fid = os.environ["LEARNING_NOTE_ID"]
    name = os.environ["LEARNING_NOTE_NAME"]
    content = Path(os.environ["LEARNING_NOTE_PIPE_FILE"]).read_text()
    description = "Your weekly note on her week with the tutor. Only admins can see this."

    form = FunctionForm(
        id=fid,
        name=name,
        content=content,
        meta=FunctionMeta(description=description, manifest={"title": name}),
        commit_message="llama-box: modules/learning-note/note-pipe.py",
    )
    existing = await Functions.get_function_by_id(fid)
    if existing is None:
        await Functions.insert_new_function(admin.id, "pipe", form)
        log(f"created function '{fid}'")
    elif existing.content != content or existing.name != name:
        await Functions.update_function_by_id(
            fid, {"name": name, "content": content, "meta": form.meta.model_dump()}, user_id=admin.id)
        log(f"updated function '{fid}'")
    if existing is None or not existing.is_active:
        await Functions.update_function_by_id(fid, {"is_active": True}, user_id=admin.id)

    model = ModelForm(
        id=fid,
        base_model_id=None,
        name=name,
        params=ModelParams(),
        meta=ModelMeta(
            description=description,
            profile_image_url="/static/favicon.png",
            capabilities={"vision": False, "file_upload": False, "web_search": False,
                          "image_generation": False, "code_interpreter": False,
                          "citations": False, "usage": False},
            suggestion_prompts=[
                {"content": "Show this week's note", "title": ["This week", "Her week so far"]},
                {"content": "Show last week's note", "title": ["Last week", "The week before"]},
                {"content": "Make it now", "title": ["Make it now", "Update this week's note"]},
                {"content": "What did she ask about animals?", "title": ["Ask about her week",
                                                                          "From what was recorded"]},
            ],
            tags=[],
        ),
        access_grants=[],  # private: admins only
        is_active=True,
        commit_message="llama-box: Weekly Note model (admin only)",
    )
    if await Models.get_model_by_id(fid) is None:
        await Models.insert_new_model(model, user_id=admin.id)
        log(f"created model '{fid}'")
    else:
        await Models.update_model_by_id(fid, model, user_id=admin.id)
        log(f"updated model '{fid}'")

    users = (await Users.get_users()).get("users", [])
    for u in users:
        if u.role != "admin":
            continue
        ui = (u.settings.ui if u.settings else None) or {}
        have = list(ui.get("pinnedModels") or [])
        if fid not in have:
            await Users.update_user_settings_by_id(u.id, {"ui": {**ui, "pinnedModels": have + [fid]}})
            log(f"pinned '{fid}' for {u.name}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:  # never stop the web UI from starting
        log(f"failed: {e!r}")
        sys.exit(0)
