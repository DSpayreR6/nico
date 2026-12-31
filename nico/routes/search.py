"""Search over the whole config (configsearch.py), Tools → search window."""
from flask import jsonify, request

from .. import configsearch


def register(app, ctx):
    _require_setup = ctx["require_setup"]
    # The last search stays until NiCo ends (Martin, 2026-12-31): in memory,
    # per config - another config has other files.
    last: dict[str, dict] = {}

    @app.route("/api/search")
    def config_search():
        """q, lock=1 (flake.lock), other=1 (all other files)."""
        nixos_dir, err = _require_setup()
        if err:
            return err
        q = request.args.get("q", "").strip()
        if not q:
            return jsonify({"error": "ERR_NO_QUERY"}), 400
        lock, other = (request.args.get(k) == "1" for k in ("lock", "other"))
        last[str(nixos_dir)] = {"q": q, "lock": lock, "other": other}
        return jsonify(configsearch.search(nixos_dir, q, lock, other))

    # "In NiCo suchen" runs in the interface itself, the options come from
    # routes/options.py; of both only the last search is kept here.
    last_nico = {"q": ""}
    last_options = {"q": "", "nixos": True, "hm": True}

    @app.route("/api/search/last")
    def config_search_last():
        """of=nico: the search in NiCo's own settings, of=options: in the
        options (with nixos, hm: 0/1); with q it is stored."""
        if request.args.get("of") == "nico":
            if "q" in request.args:
                last_nico["q"] = request.args["q"].strip()
            return jsonify(last_nico)
        if request.args.get("of") == "options":
            if "q" in request.args:
                last_options.update(q=request.args["q"].strip(),
                                    **{k: request.args.get(k) != "0" for k in ("nixos", "hm")})
            return jsonify(last_options)
        nixos_dir, err = _require_setup()
        if err:
            return err
        return jsonify(last.get(str(nixos_dir)) or {"q": "", "lock": False, "other": False})

    @app.route("/api/search/file")
    def config_search_file():
        """A file without an editor in NiCo (a script, a README), to read."""
        nixos_dir, err = _require_setup()
        if err:
            return err
        text = configsearch.read_other(nixos_dir, request.args.get("path", ""))
        if text is None:
            return jsonify({"error": "ERR_FILE_NOT_FOUND"}), 404
        return jsonify({"content": text})
