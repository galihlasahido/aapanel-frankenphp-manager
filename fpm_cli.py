#!/www/server/panel/pyenv/bin/python3
# coding: utf-8
"""Command-line entry to the FrankenPHP Manager, for scripts and AI agents.

Never edit /www/server/frankenphp/Caddyfile or config.json by hand: the plugin
rewrites the whole Caddyfile from config.json on every save (including the CC
Defense timer), so hand-written blocks disappear. Use this instead - it goes
through the same validation, lock and apply path as the panel.

It is local and root-only by design: no network listener, no token. The panel
side of the same functions stays behind the aaPanel login.

    fpm-site list
    fpm-site show example.com
    fpm-site add example.com --mode waf_proxy --backend 127.0.0.1:9000 --dry-run
    fpm-site update example.com --max-body 10MB
    fpm-site remove example.com --yes
    fpm-site status
    fpm-site drift --diff
"""
import sys, os, json, argparse, time, io, contextlib

PLUGIN_DIR = os.path.dirname(os.path.realpath(__file__))
AUDIT_LOG = "/var/log/frankenphp-manager-cli.log"

# Form fields the panel sends as text; stored as lists/dicts in config.json.
LIST_FIELDS = ("waf_whitelist", "waf_bypass_paths", "waf_allowed_methods", "waf_upload_filter_list", "backends")
BOOL_FIELDS = ("force_https", "waf_upload_filter_enabled", "cc_enabled", "waf_autoblock_enabled", "backend_tls",
               "backend_tls_insecure", "worker_enabled", "skip_waf", "force_http1")
PLAIN_FIELDS = ("mode", "email", "waf_engine", "waf_paranoia", "waf_threshold", "waf_custom_rules",
                "waf_upload_filter_mode", "cc_threshold", "cc_window", "waf_autoblock_threshold",
                "waf_autoblock_window", "lb_policy", "health_uri", "health_interval", "backend_tls_server_name",
                "root", "worker_script", "worker_num", "worker_type", "max_body_size", "tls_cert", "tls_key", "root_redirect")
SETTABLE = set(LIST_FIELDS) | set(BOOL_FIELDS) | set(PLAIN_FIELDS) | {"waf_blacklist", "worker_env"}


class Form(object):
    """Stands in for aaPanel's request object: `'x' in get` and `get.x`."""

    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __contains__(self, key):
        return key in self.__dict__


def site_to_form(site):
    """Existing site -> the field set a panel save would send, so an update that
    changes one field leaves every other one as it is."""
    f = {"domain": site["domain"]}
    for k in PLAIN_FIELDS:
        if site.get(k) not in (None, ""):
            f[k] = str(site[k])
    for k in BOOL_FIELDS:
        if k in site:
            f[k] = "1" if site[k] else "0"
    for k in LIST_FIELDS:
        if site.get(k):
            f[k] = "\n".join(site[k])
    if site.get("waf_blacklist_manual"):
        f["waf_blacklist"] = "\n".join(site["waf_blacklist_manual"])
    if site.get("worker_env"):
        f["worker_env"] = "\n".join("%s=%s" % kv for kv in site["worker_env"].items())
    # basic_auth_* deliberately omitted: "not sent" means "unchanged" in the plugin.
    return f


def load_manager():
    sys.path.insert(0, PLUGIN_DIR)
    # aaPanel's `public` prints while importing; keep stdout clean for --json.
    with contextlib.redirect_stdout(io.StringIO()):
        from frankenphp_main import frankenphp_main
    return frankenphp_main()


def audit(argv, result):
    try:
        who = os.environ.get("SUDO_USER") or os.environ.get("USER") or "root"
        with open(AUDIT_LOG, "a") as f:
            os.chmod(AUDIT_LOG, 0o600)
            f.write("%s user=%s argv=%s result=%s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S%z"), who, json.dumps(argv), result))
    except Exception:
        pass


def apply_options(form, args):
    if args.mode:
        form["mode"] = args.mode
    if args.backend:
        form["backends"] = "\n".join(args.backend)
    if args.root:
        form["root"] = args.root
    if args.force_https is not None:
        form["force_https"] = "1" if args.force_https else "0"
    if args.waf is not None:
        form["skip_waf"] = "0" if args.waf else "1"
    if args.max_body is not None:
        form["max_body_size"] = args.max_body
    for item in args.set or []:
        if "=" not in item:
            sys.exit("--set expects key=value, got: %s" % item)
        k, v = item.split("=", 1)
        if k not in SETTABLE:
            sys.exit("unknown field for --set: %s (allowed: %s)" % (k, ", ".join(sorted(SETTABLE))))
        form[k] = v.replace(",", "\n") if k in LIST_FIELDS or k == "waf_blacklist" else v
    return form


def finish(m, result, args, argv):
    dry = getattr(args, "dry_run", False)
    msg = result.get("msg", "") if isinstance(result, dict) else str(result)
    ok = bool(result.get("status")) if isinstance(result, dict) else False
    if dry and msg == "DRY-RUN":
        diff = getattr(m, "_dry_run_diff", "")
        print(diff if diff else "(no change to the Caddyfile)")
        print("\nDRY-RUN: valid configuration, nothing was changed.")
        return 0
    audit(argv, "ok" if ok else "FAILED: %s" % msg)
    print(("OK: " if ok else "FAILED: ") + msg)
    return 0 if ok else 1


def main(argv):
    ap = argparse.ArgumentParser(prog="fpm-site", description="Manage FrankenPHP Manager sites from the shell (root only).")
    sub = ap.add_subparsers(dest="cmd")
    sub.required = True
    p = sub.add_parser("list", help="list registered sites"); p.add_argument("--json", action="store_true")
    p = sub.add_parser("show", help="print one site's stored configuration"); p.add_argument("domain")
    for name in ("add", "update"):
        p = sub.add_parser(name, help="%s a site" % name)
        p.add_argument("domain")
        p.add_argument("--mode", choices=("php", "waf_php", "waf_proxy"))
        p.add_argument("--backend", action="append", help="host:port, repeatable (waf_proxy)")
        p.add_argument("--root", help="document root (php modes)")
        p.add_argument("--force-https", dest="force_https", action="store_true", default=None)
        p.add_argument("--no-force-https", dest="force_https", action="store_false")
        p.add_argument("--waf", dest="waf", action="store_true", default=None, help="run Coraza WAF in front of the site")
        p.add_argument("--no-waf", dest="waf", action="store_false", help="skip the WAF (skip_waf)")
        p.add_argument("--max-body", help="request body cap, e.g. 5MB")
        p.add_argument("--set", action="append", metavar="KEY=VALUE", help="any other form field")
        p.add_argument("--dry-run", action="store_true", help="validate and print the Caddyfile diff, change nothing")
    p = sub.add_parser("remove", help="remove a site")
    p.add_argument("domain"); p.add_argument("--yes", action="store_true"); p.add_argument("--dry-run", action="store_true")
    for name in ("enable", "disable"):
        p = sub.add_parser(name, help="%s a site without removing it" % name); p.add_argument("domain")
    sub.add_parser("status", help="service state and manual-edit check")
    p = sub.add_parser("drift", help="show manual edits found in the Caddyfile"); p.add_argument("--diff", action="store_true")
    p = sub.add_parser("resolve-drift", help="discard manual edits and rebuild from config.json")
    p.add_argument("--discard-manual-edits", action="store_true")
    args = ap.parse_args(argv)

    if os.geteuid() != 0:
        sys.exit("fpm-site must run as root on the server itself.")

    m = load_manager()
    cfg = m._get_config()
    sites = cfg.get("sites", [])
    find = lambda d: next((s for s in sites if s["domain"] == d), None)

    if args.cmd == "list":
        if args.json:
            print(json.dumps([{"domain": s["domain"], "mode": s.get("mode"), "enabled": s.get("enabled", True),
                               "backends": s.get("backends"), "root": s.get("root")} for s in sites], indent=1))
        else:
            for s in sites:
                print("%-45s %-10s %-8s %s" % (s["domain"], s.get("mode", "php"), "on" if s.get("enabled", True) else "STOPPED",
                                               ",".join(s.get("backends") or []) or s.get("root", "")))
        return 0
    if args.cmd == "show":
        s = find(args.domain)
        if not s:
            sys.exit("not registered: %s" % args.domain)
        s = dict(s)
        s["basic_auth_users"] = [u.get("username") for u in s.get("basic_auth_users") or []]
        print(json.dumps(s, indent=1, ensure_ascii=False))
        return 0
    if args.cmd == "status":
        drift = m._drift_for_ui()
        print("service running : %s" % m._service_running())
        print("sites           : %d" % len(sites))
        print("manual edits    : %s" % ("YES - saves are blocked, see `fpm-site drift`" if drift else "none"))
        return 1 if drift else 0
    if args.cmd == "drift":
        r = m.GetCaddyfileDrift(Form())
        if not r.get("drift"):
            print(r.get("msg"))
            return 0
        print("not in config.json : %s" % (", ".join(r["drift"]["unmanaged"]) or "-"))
        print("missing from file  : %s" % (", ".join(r["drift"]["missing"]) or "-"))
        print("copy kept at       : %s" % r["drift"]["backup"])
        if args.diff:
            print(r.get("diff", ""))
        return 1
    if args.cmd == "resolve-drift":
        if not args.discard_manual_edits:
            sys.exit("refusing: pass --discard-manual-edits (a copy of the edited file is kept).")
        return finish(m, m.ResolveCaddyfileDrift(Form(confirm="1")), args, argv)

    m._dry_run = bool(getattr(args, "dry_run", False))
    if args.cmd == "add":
        form = apply_options({"domain": args.domain, "mode": "waf_proxy" if args.backend else "php", "force_https": "1"}, args)
        return finish(m, m.AddSite(Form(**form)), args, argv)
    if args.cmd == "update":
        s = find(args.domain)
        if not s:
            sys.exit("not registered: %s" % args.domain)
        return finish(m, m.UpdateSite(Form(**apply_options(site_to_form(s), args))), args, argv)
    if args.cmd == "remove":
        if not (args.yes or args.dry_run):
            sys.exit("refusing: pass --yes to remove %s" % args.domain)
        return finish(m, m.RemoveSite(Form(domain=args.domain)), args, argv)
    if args.cmd in ("enable", "disable"):
        fn = m.StartSite if args.cmd == "enable" else m.StopSite
        return finish(m, fn(Form(domain=args.domain)), args, argv)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
