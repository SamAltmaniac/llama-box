"""Install Show and Tell into Open WebUI's database.

Runs before every Open WebUI start (ExecStartPre), next to the tutor's
sync-preset.py and My Diary's sync-journal.py and in the same way: through
Open WebUI's own database layer, never blocking the web UI (the unit runs it
with "-", failures are logged).

  - writes show-and-tell.py as an active "pipe" function (its model id is
    SHOWTELL_ID), owned by the admin account
  - registers that model, readable by every signed-in user
  - adds it to the sidebar of every non-admin account, after what is pinned
    there already (the tutor, Story Time, My Diary)
"""

import asyncio
import json
import os
import sys
from pathlib import Path


def log(msg):
    print(f"showtell-sync: {msg}", flush=True)


async def main():
    db = os.path.join(os.environ.get("DATA_DIR", "."), "webui.db")
    if not os.path.exists(db):
        log("no database yet; Show and Tell is added after the first sign-up and a restart")
        return

    from open_webui.models.functions import FunctionForm, FunctionMeta, Functions
    from open_webui.models.models import ModelForm, ModelMeta, ModelParams, Models
    from open_webui.models.users import Users

    admin = await Users.get_super_admin_user()
    if admin is None:
        log("no admin account yet; skipped")
        return

    fid = os.environ["SHOWTELL_ID"]
    name = os.environ["SHOWTELL_NAME"]
    content = Path(os.environ["SHOWTELL_PIPE_FILE"]).read_text()
    description = "Show it a picture from Sketch and tell it all about it: it goes in your diary."

    form = FunctionForm(
        id=fid,
        name=name,
        content=content,
        meta=FunctionMeta(description=description, manifest={"title": name}),
        commit_message="llama-box: modules/show-and-tell/show-and-tell.py",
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

    suggestions = [{"content": q, "title": [q, ""]}
                   for q in json.loads(os.environ.get("SHOWTELL_SUGGESTIONS", "[]"))]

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
            voice={"voice": os.environ.get("AUDIO_TTS_VOICE", "")},
            suggestion_prompts=suggestions,
            tags=[],
        ),
        access_grants=[{"principal_type": "user", "principal_id": "*", "permission": "read"}],
        is_active=True,
        commit_message="llama-box: show and tell model",
    )
    if await Models.get_model_by_id(fid) is None:
        await Models.insert_new_model(model, user_id=admin.id)
        log(f"created model '{fid}'")
    else:
        await Models.update_model_by_id(fid, model, user_id=admin.id)
        log(f"updated model '{fid}'")

    # In children's sidebars, after the tutor and anything else pinned there.
    tutor = os.environ.get("TUTOR_PRESET")
    first = [json.loads(tutor)["id"]] if tutor else []
    users = (await Users.get_users()).get("users", [])
    for u in users:
        if u.role == "admin":
            continue
        ui = (u.settings.ui if u.settings else None) or {}
        pinned = list(ui.get("pinnedModels") or [])
        wanted = pinned + [m for m in first + [fid] if m not in pinned]
        if wanted != pinned:
            await Users.update_user_settings_by_id(u.id, {"ui": {"pinnedModels": wanted}})
            log(f"pinned {wanted} for {u.name}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:  # never stop the web UI from starting
        log(f"failed: {e!r}")
        sys.exit(0)
