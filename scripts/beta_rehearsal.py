"""Local-only integration test for the landing page, Swift API client and admin browser."""

import os
import secrets
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
API = "http://127.0.0.1:8472"


def serve():
    import uvicorn

    sys.path.insert(0, str(ROOT / "ios/scripts"))
    import dev_backend
    from app import accounts, db

    dev_backend.configure_fakes()
    db.init_db()
    admin, _ = accounts.create_user("Rehearsal", "admin")
    accounts.set_password(admin["id"], os.environ["BETA_ADMIN_PASSWORD"])
    for i, (slot, category, size, price) in enumerate(
        [
            ("top", "shirt", "M", 45),
            ("bottom", "trousers", "32", 65),
            ("shoes", "boots", "9", 75),
        ]
    ):
        for n, brand in enumerate(("Studio", "Coast", "Orchard")):
            key = f"piece-{i}-{n}"
            db.insert_items(
                [
                    {
                        "id": key,
                        "title": f"{brand} {category}",
                        "brand": brand,
                        "source": "fixture",
                        "source_url": f"https://{brand.lower()}.invalid/{key}",
                        "image_url": f"https://images.invalid/{key}.jpg",
                        "price_gbp": price + n,
                        "size": size,
                        "availability": "InStock",
                        "condition_hint": "new",
                        "gender_hint": "m",
                    }
                ]
            )
            db.save_tags(
                key,
                {
                    "slot": slot,
                    "category": category,
                    "gender": "menswear",
                    "colours": ["navy"],
                    "aesthetics": ["workwear"],
                    "fit": "regular",
                    "era": "contemporary",
                    "condition": "new",
                    "formality": 2,
                    "materials": ["cotton"],
                    "niche": 0.5,
                    "logo_heavy": False,
                    "one_line": f"Deep navy {category}.",
                },
                None,
            )
    uvicorn.run(dev_backend.app, host="127.0.0.1", port=8472, access_log=False)


def main():
    with (
        tempfile.TemporaryDirectory(prefix="quenya-beta-") as tmp,
        ExitStack() as stack,
    ):
        work = Path(tmp)
        env = {
            k: v
            for k, v in os.environ.items()
            if k
            in (
                "PATH",
                "HOME",
                "LANG",
                "TMPDIR",
                "PLAYWRIGHT_BROWSERS_PATH",
                "BROWSER_PATH",
                "BETA_OUTPUT_PATH",
            )
        }
        invite = work / "invite"
        env.update(
            PYTHON_DOTENV_DISABLED="1",
            QUENYA_DATABASE_URL="",
            QUENYA_WARM_CACHES="0",
            DB_PATH=str(work / "beta.db"),
            QUENYA_BETA_TWO_STYLES="1",
            QUENYA_TEST_ORDERS="1",
            QUENYA_APP_URL="http://127.0.0.1:5413",
            QUENYA_API=API,
            BETA_ADMIN_PASSWORD=secrets.token_urlsafe(24),
            BETA_INVITE_PATH=str(invite),
        )
        client = work / "journey"
        subprocess.run(
            [
                "swiftc",
                "-module-cache-path",
                str(work / "modules"),
                *[
                    f"ios/Quenya/API/{name}.swift"
                    for name in ("APIClient", "Models", "TokenStore")
                ],
                "scripts/BetaJourney.swift",
                "-o",
                client,
            ],
            cwd=ROOT,
            check=True,
        )

        def launch(command, cwd=ROOT):
            proc = subprocess.Popen(command, env=env, cwd=cwd)

            def stop():
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=10)

            stack.callback(stop)
            return proc

        api = launch([sys.executable, __file__, "serve"])
        apps = {API + "/api/ready": api}
        for folder, port in [("marketing", 5414), ("frontend", 5413)]:
            apps[f"http://127.0.0.1:{port}/"] = launch(
                [
                    "node",
                    "node_modules/vite/bin/vite.js",
                    "preview",
                    "--host",
                    "127.0.0.1",
                    "--strictPort",
                    "--port",
                    str(port),
                ],
                ROOT / folder,
            )
        for url, proc in apps.items():
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError(f"Could not start {url}")
                try:
                    with urlopen(url, timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    pass
                time.sleep(0.15)
            else:
                raise TimeoutError(url)
        if any(p.poll() is not None for p in apps.values()):
            raise RuntimeError("Local server stopped")
        browser = launch([sys.executable, "scripts/beta_browser.py"])
        for _ in range(300):
            if invite.exists():
                break
            if browser.poll() is not None:
                raise RuntimeError("Browser signup failed")
            time.sleep(0.2)
        else:
            raise TimeoutError("Missing invite")
        subprocess.run(
            [client], input=invite.read_bytes(), env=env, check=True, timeout=120
        )
        if browser.wait(timeout=35):
            raise RuntimeError("Browser fulfilment failed")
        print("Private beta rehearsal passed")


if __name__ == "__main__":
    if sys.argv[1:] == ["serve"] and os.getenv("BETA_ADMIN_PASSWORD"):
        serve()
    else:
        main()
