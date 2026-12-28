"""Test: NiCo Terminal – der Validator wählt diesen Rechner vor
(Martin, 2026-12-28; wie admin.js runValidation, Browser-Test
test_validate_host_ui).

Die Host-Auswahl bekommt als Vorgabe, was /api/rebuild/default-host sagt;
ohne Antwort (Fehler) keine Vorgabe, dann gilt der erste Host.
"""
import asyncio, sys  # noqa: F401
from terminal_env import ApiError, check, client, finish  # noqa: F401
from nico.terminal.app import HostPicker, NicoTerminal  # noqa: E402

HOSTS = ["nix-desktop", "nix-laptop", "nix-vm"]


async def run(default_answer):
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        asked = []

        async def save_all():
            return True

        async def ask(screen):
            asked.append(screen)
            return None                     # cancelled: nothing runs

        real = app.client.request

        def request(method, path, body=None, **kw):
            if path == "/api/rebuild/default-host":
                if isinstance(default_answer, Exception):
                    raise default_answer
                return {"default_host": default_answer}
            return real(method, path, body, **kw)

        app._save_all_open = save_all
        app._flake_hosts = lambda: {"flake_mode": True, "hosts": HOSTS}
        app._ask = ask
        app.client.request = request
        try:
            await app._run_validation()
        finally:
            app.client.request = real
        return asked


print("1. Dieser Rechner ist nix-laptop")
asked = asyncio.run(run("nix-laptop"))
check("Host-Auswahl gezeigt", len(asked) == 1 and isinstance(asked[0], HostPicker), asked)
check("nix-laptop vorgewählt", asked and asked[0].default == "nix-laptop", asked and asked[0].default)

print("\n2. Route antwortet nicht")
asked = asyncio.run(run(ApiError("ERR_X", 500)))
check("keine Vorgabe: der erste Host", asked and asked[0].default is None, asked and asked[0].default)

finish()
