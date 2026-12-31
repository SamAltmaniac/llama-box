"""Make Open WebUI's database match the tutor settings in the repo.

Runs before every Open WebUI start (ExecStartPre), with the same user, state
directory and environment, through Open WebUI's own database layer:

  - creates or updates the "tutor" model: the system prompt, its base model,
    voice and starter questions. The prompt's {{USER_NAME}} is filled in by
    Open WebUI with the signed-in account's name.
    Every signed-in user can read it. Its base model is registered too
    (a preset needs read access to its base model), hidden from the model
    picker and given the same prompt, so a child's account only gets the tutor.
  - with "plainChat" set, adds a second entry on the same base model without
    the tutor's prompt. It has no access grants, so only admins see it.
  - turns on "read answers aloud" for every non-admin account.

Needs an admin account to own the preset, so on the very first start (before
anyone has signed up) it only says so and exits. Never blocks the web UI:
the unit runs it with "-", and every failure is logged and swallowed.
"""

import asyncio
import json
import os
import sys


def log(msg):
    print(f"tutor-sync: {msg}", flush=True)


async def main():
    db = os.path.join(os.environ.get("DATA_DIR", "."), "webui.db")
    if not os.path.exists(db):
        log("first start: no database yet. Sign up in the web UI (the first account becomes admin), "
            "create the child's account, then: sudo systemctl restart open-webui")
        return

    from open_webui.models.models import ModelForm, ModelMeta, ModelParams, Models
    from open_webui.models.users import Users

    admin = await Users.get_super_admin_user()
    if admin is None:
        log("no admin account yet. Sign up in the web UI (the first account becomes admin), "
            "create the child's account, then: sudo systemctl restart open-webui")
        return

    with open(os.environ["TUTOR_PROMPT_FILE"]) as f:
        prompt = f.read().strip()
    cfg = json.loads(os.environ["TUTOR_PRESET"])

    form = ModelForm(
        id=cfg["id"],
        base_model_id=cfg["baseModel"],
        name=cfg["name"],
        params=ModelParams(system=prompt, **cfg["params"]),
        meta=ModelMeta(
            description=cfg["description"],
            profile_image_url="/static/favicon.png",
            capabilities={
                "vision": False,
                "file_upload": False,
                "web_search": False,
                "image_generation": False,
                "code_interpreter": False,
                "citations": False,
                "usage": False,
            },
            voice={"voice": cfg["voice"]},
            suggestion_prompts=[{"content": q, "title": [q, ""]} for q in cfg["suggestions"]],
            tags=[],
        ),
        # Readable by every signed-in user.
        access_grants=[{"principal_type": "user", "principal_id": "*", "permission": "read"}],
        is_active=True,
        commit_message="llama-box: settings.nix tutor preset",
    )

    # Open WebUI only lets a user run a preset if they may also read its base
    # model, and the base must stay active. So the base model is
    # registered readable by everyone, hidden from the model picker, and
    # given the same system prompt: picked some other way (a ?models= link),
    # it is still the tutor.
    base = ModelForm(
        id=cfg["baseModel"],
        base_model_id=None,
        name=cfg["baseModel"],
        params=ModelParams(system=prompt, **cfg["params"]),
        meta=ModelMeta(description="Used through the tutor preset", hidden=True),
        access_grants=[{"principal_type": "user", "principal_id": "*", "permission": "read"}],
        is_active=True,
        commit_message="llama-box: base model for the tutor preset",
    )

    forms = [base, form]

    # The same model without the tutor's prompt, for the parent. No access
    # grants: Open WebUI then shows it to admin accounts only.
    plain_id = f"{cfg['baseModel']}-chat"
    if cfg.get("plainChat"):
        forms.append(ModelForm(
            id=plain_id,
            base_model_id=cfg["baseModel"],
            name=f"{cfg['baseModel']} (plain chat)",
            params=ModelParams(),
            meta=ModelMeta(description="The tutor's model without the tutor's prompt. Admins only."),
            access_grants=[],
            is_active=True,
            commit_message="llama-box: plain chat for admins",
        ))

    for f in forms:
        if await Models.get_model_by_id(f.id) is None:
            await Models.insert_new_model(f, user_id=admin.id)
            log(f"created model '{f.id}'")
        else:
            await Models.update_model_by_id(f.id, f, user_id=admin.id)
            log(f"updated model '{f.id}'")

    # Read answers aloud for children's (non-admin) accounts.
    users = (await Users.get_users()).get("users", [])
    for u in users:
        if u.role == "admin":
            continue
        ui = (u.settings.ui if u.settings else None) or {}
        wanted = {"responseAutoPlayback": True, "models": [form.id]}
        if any(ui.get(k) != v for k, v in wanted.items()):
            # A patch: other UI settings are kept.
            await Users.update_user_settings_by_id(u.id, {"ui": wanted})
            log(f"read-aloud on, tutor as default model, for {u.name}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:  # never stop the web UI from starting
        log(f"failed: {e!r}")
        sys.exit(0)
