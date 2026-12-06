#!/usr/bin/python
# coding: utf-8
import sys, os, json, time, re, sqlite3, socket, ipaddress, subprocess
import fcntl, hashlib, functools, threading, contextlib, difflib

os.chdir("/www/server/panel")
sys.path.append("class/")
import public


WRAPPER_PHP_CLI = r'''#!/bin/bash
# Command `php` sistem -> PHP embedded FrankenPHP.
#
# KENAPA ADA TERJEMAHAN DI SINI: subcommand `frankenphp php-cli` hanya mengenal DUA
# bentuk, `php-cli <script> [args]` dan `php-cli -r <kode>`. Flag PHP lain (-v, -m,
# -i, -f, -d, -n, -a) tidak dikenalnya - dan yang keluar bukan "opsi tidak dikenal"
# melainkan `Failed opening required '-version'`, seolah ada berkas hilang. Padahal
# menamai diri `php` di /usr/bin adalah sebuah janji: composer, skrip pemasangan,
# dan CI rutin memanggil `php -v` atau `php -m` sekadar untuk mengenali PHP yang
# terpasang, lalu menyimpulkan PHP-nya rusak.
export HOME=__DIR__/home
export XDG_DATA_HOME=__DIR__/home/.local/share
export XDG_CONFIG_HOME=__DIR__/home/.config
export PHPRC=__DIR__

FRANKENPHP=__BIN__
BASE_INI=__DIR__/php.ini
FP_TMPDIR=""

php_run() {
    if [ -n "$FP_TMPDIR" ]; then
        "$FRANKENPHP" php-cli "$@"
        status=$?
        rm -rf "$FP_TMPDIR"
        exit $status
    fi
    exec "$FRANKENPHP" php-cli "$@"
}

action=""
no_ini=0
ini_args=()

while [ $# -gt 0 ]; do
    case "$1" in
        # PHP asli menerima opsi panjang berawalan SATU strip (`php -version`) selain dua
        # strip, jadi keduanya dikenali di sini - bentuk satu strip itu yang paling sering
        # diketik orang, dan dulu justru itu yang jatuh ke pesan berkas hilang.
        -v|--version|-version) action=version; shift ;;
        -m|--modules|-modules) action=modules; shift ;;
        -i|--info|-info) action=info; shift ;;
        --ini|-ini) action=ini; shift ;;
        -h|--help|-help|-\?) action=help; shift ;;
        -a|--interactive|-interactive)
            echo "php: shell interaktif (-a) tidak tersedia di PHP embedded FrankenPHP." >&2
            echo "     Pakai:  php -r '<kode>'" >&2
            exit 1
            ;;
        -n|--no-php-ini|-no-php-ini) no_ini=1; shift ;;
        -d|--define|-define) ini_args+=("$2"); shift 2 ;;
        -d*) ini_args+=("${1#-d}"); shift ;;
        -f|--file|-file) shift ;;
        --) shift; break ;;
        -r|--run|-run) break ;;
        -*)
            echo "php: opsi $1 tidak didukung oleh PHP embedded FrankenPHP." >&2
            echo "     Yang didukung: -v -m -i --ini -d -n -f -r, dan menjalankan berkas skrip." >&2
            exit 1
            ;;
        *) break ;;
    esac
done

# `-d`/`-n` diterjemahkan jadi php.ini sementara, karena FrankenPHP tidak menerima
# keduanya sebagai flag. PHPRC diarahkan ke sana untuk satu proses ini saja.
if [ ${#ini_args[@]} -gt 0 ] || [ "$no_ini" -eq 1 ]; then
    FP_TMPDIR=$(mktemp -d)
    if [ "$no_ini" -eq 0 ] && [ -f "$BASE_INI" ]; then
        cat "$BASE_INI" > "$FP_TMPDIR/php.ini"
    else
        : > "$FP_TMPDIR/php.ini"
    fi
    for kv in "${ini_args[@]}"; do
        printf '%s\n' "$kv" >> "$FP_TMPDIR/php.ini"
    done
    export PHPRC="$FP_TMPDIR"
fi

case "$action" in
    version)
        php_run -r 'printf("PHP %s (cli) (NTS)\nCopyright (c) The PHP Group\nZend Engine v%s, Copyright (c) Zend Technologies\n", PHP_VERSION, zend_version());'
        ;;
    modules)
        php_run -r '$e = get_loaded_extensions(); sort($e); echo "[PHP Modules]\n", implode("\n", $e), "\n\n[Zend Modules]\n"; $z = get_loaded_extensions(true); sort($z); if ($z) { echo implode("\n", $z), "\n"; }'
        ;;
    info)
        # phpinfo() di sini mengeluarkan HTML meski PHP_SAPI melaporkan "cli": FrankenPHP
        # tidak menyetel phpinfo_as_text seperti binary PHP CLI asli. Tag-nya dilucuti
        # supaya `php -i` bisa dibaca dan bisa di-grep sebagaimana lazimnya dipakai.
        php_run -r 'ob_start(); phpinfo(); $out = ob_get_clean(); if (stripos($out, "<html") !== false || stripos($out, "<table") !== false) { $out = preg_replace("#<(style|script)[^>]*>.*?</\\1>#is", "", $out); $out = html_entity_decode(strip_tags(str_replace(array("</tr>", "</h2>", "</h1>"), "\n", $out)), ENT_QUOTES); $out = preg_replace("/\n{3,}/", "\n\n", $out); } echo $out;'
        ;;
    ini)
        php_run -r 'printf("Configuration File (php.ini) Path: %s\nLoaded Configuration File: %s\nScan for additional .ini files in: %s\nAdditional .ini files parsed: %s\n", PHP_CONFIG_FILE_PATH, php_ini_loaded_file() ?: "(none)", PHP_CONFIG_FILE_SCAN_DIR ?: "(none)", php_ini_scanned_files() ?: "(none)");'
        ;;
    help)
        cat >&2 <<'USAGE'
Penggunaan: php [opsi] <berkas> [argumen...]
            php [opsi] -r <kode>
            php [opsi] < berkas

PHP di sini adalah PHP embedded FrankenPHP, dijalankan lewat `frankenphp php-cli`.
Opsi yang didukung:
  -v, --version     tampilkan versi PHP
  -m, --modules     daftar extension yang termuat
  -i, --info        keluaran phpinfo()
      --ini         lokasi berkas php.ini yang dipakai
  -d key=value      setel direktif ini (boleh berulang)
  -n                jalankan tanpa php.ini
  -f <berkas>       jalankan berkas skrip
  -r <kode>         jalankan kode inline
Opsi lain (mis. -a) tidak tersedia.
USAGE
        [ -n "$FP_TMPDIR" ] && rm -rf "$FP_TMPDIR"
        exit 0
        ;;
esac

# Tanpa argumen sama sekali, PHP asli membaca skrip dari stdin - bentuk yang dipakai
# pemasang seperti `curl ... | php`. FrankenPHP tidak bisa, jadi stdin ditampung dulu.
if [ $# -eq 0 ]; then
    if [ -t 0 ]; then
        echo "php: tidak ada skrip yang diberikan. Lihat 'php --help'." >&2
        [ -n "$FP_TMPDIR" ] && rm -rf "$FP_TMPDIR"
        exit 1
    fi
    [ -n "$FP_TMPDIR" ] || FP_TMPDIR=$(mktemp -d)
    cat > "$FP_TMPDIR/stdin.php"
    php_run "$FP_TMPDIR/stdin.php"
fi

php_run "$@"
'''

class _ConfigBusy(Exception):
    """Another writer held the config lock for longer than the timeout."""


def _locked(fn):
    """Serialize one whole read-modify-write of config.json + Caddyfile.

    Every mutating entry point reads config.json, builds a candidate, applies
    the Caddyfile and writes config.json back. Without a lock two writers (a
    panel save, the CLI, the CC Defense timer) each start from their own
    snapshot and the slower one silently undoes the other. The read happens
    inside the wrapped method, so it always sees the latest saved state.
    """
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            with self._config_lock():
                if not self._config_parse_ok():
                    return public.ReturnMsg(False, self._t("config_unreadable"))
                return fn(self, *args, **kwargs)
        except _ConfigBusy:
            return public.ReturnMsg(False, self._t("config_busy"))
    return wrapper


class frankenphp_main:
    __install_dir = "/www/server/frankenphp"
    __bin = __install_dir + "/bin/frankenphp"
    # Socket admin Caddy - dipakai untuk reload tanpa memutus koneksi.
    # Ditaruh di dalam install dir yang memang sudah chown www:www, supaya
    # frankenphp (jalan sebagai www) bisa membuatnya tanpa izin tambahan.
    __admin_socket = __install_dir + "/run/admin.sock"
    __config_file = __install_dir + "/config.json"
    __caddyfile = __install_dir + "/Caddyfile"
    # Kunci antar-proses untuk semua penulis config.json/Caddyfile (panel, CLI, timer).
    # Sengaja di /run (hanya root yang bisa menulis), bukan di install dir yang chown
    # www:www atau /run/lock yang world-writable - situs yang jebol tidak boleh bisa
    # membuat atau menahan kunci ini.
    __lock_file = "/run/frankenphp-manager.lock"
    __lock_timeout = 45
    __lock_thread = threading.RLock()
    __lock_depth = 0
    __lock_fd = None
    # sha256 Caddyfile terakhir yang DITULIS plugin ini - dasar deteksi edit manual.
    __caddyfile_hash_file = __install_dir + "/data/caddyfile.sha256"
    # Field situs yang tidak ada di formulir panel; dibawa apa adanya di setiap simpan.
    __config_only_keys = ("skip_waf", "max_body_size", "tls_cert", "tls_key", "force_http1", "root_redirect")
    __body_size_re = re.compile(r'^[0-9]{1,6}(B|KB|MB|GB|kb|mb|gb)$')
    __install_log = "/tmp/frankenphp_install.log"
    __plugin_dir = "/www/server/panel/plugin/frankenphp"
    __service = "frankenphp"
    __stats_db_file = __install_dir + "/data/stats.db"
    __stats_service = "frankenphp-statscollect"
    __stats_intervals = (1, 5, 15, 30, 60)
    __geoip_dir = __install_dir + "/data/geoip"
    __geoip_csv_v4 = __geoip_dir + "/dbip-country-ipv4.csv"
    __geoip_csv_v6 = __geoip_dir + "/dbip-country-ipv6.csv"
    # request_log (per-request mentah, buat drill-down "lihat daftar request status 2xx/3xx/dst")
    # jauh lebih besar volumenya dari tabel agregat lain, jadi dibatasi 30 hari (beda dari
    # keputusan retensi tak terbatas utk data agregat) supaya stats.db tidak membengkak tanpa batas.
    __request_log_retention_days = 30
    # IP yang tercatat pernah MEMBUKA halaman plugin ini (artinya lolos login aaPanel),
    # dipakai sebagai pagar supaya auto-block tidak pernah mengunci operatornya sendiri.
    __admin_ips_file = __install_dir + "/data/admin_ips.json"
    __admin_ip_ttl_days = 7

    # ---- i18n ----
    __lang_file = __install_dir + "/data/lang.json"
    __langs = ("en", "id")

    __i18n = {
        "en": {
            "not_installed": "FrankenPHP is not installed",
            "already_installed": "FrankenPHP is already installed",
            "gh_token_too_short": "Invalid token (too short)",
            "gh_token_saved": "GitHub token saved",
            "gh_token_removed": "GitHub token removed",
            "spc_version_invalid": "Invalid static-php-cli version format (e.g. 2.8.5)",
            "spc_refresh_fetch_failed": "Failed to fetch/parse config/ext.json for version {version} - check whether that release tag actually exists in static-php-cli",
            "spc_refresh_too_few": "Result has too few extensions ({count}) - the URL/version is likely wrong, not applied",
            "spc_refresh_success": "Extension list updated to static-php-cli {version} ({count} extensions total)",
            "spc_refresh_added": ". New: {list}",
            "spc_refresh_removed": ". Removed: {list}",
            "more_suffix": " and more",
            "php_version_invalid": "Invalid PHP version format (e.g. 8.2 or 8.2.28)",
            "pick_min_1_ext": "Select at least 1 extension",
            "unknown_extensions": "Unknown extension(s): {list}",
            "conflicting_extensions": "Extension conflict: {hook} already includes {pdo} - static-php-cli does not allow enabling both together. Remove {pdo} from the list (or disable {hook}) and try again.",
            "custom_build_started": "Custom build started in the background (can take 15-40+ minutes, static-php-cli {spc_version}) - safe to leave, progress also appears in aaPanel's Task menu",
            "unknown_php_version_choice": "Unknown PHP version choice: {version}",
            "internal_release_tag_invalid": "Internal release tag is invalid",
            "install_started": "Installation started in the background - safe to leave, progress also appears in aaPanel's Task menu",
            "rebuild_started": "Rebuild started in the background (can take 15-40+ minutes, static-php-cli {spc_version}). The current binary keeps serving until the new one is built and verified; site and systemd configuration are left untouched",
            "not_installed": "FrankenPHP is not installed yet - use Install first",
            "read_installed_ext_failed": "Could not read the extension list from the installed binary",
            "uninstalled": "FrankenPHP has been removed",
            "port_invalid": "Invalid port",
            "port_range": "Port must be between 1-65535",
            "root_dir_not_found": "Root directory not found: {root}",
            "port_in_use": "Port {port} is already used by another process",
            "domain_format_invalid": "Invalid domain format: {domain}",
            "domain_already_registered": "Domain {domain} is already registered",
            "domain_not_found": "Domain {domain} not found",
            "domain_required": "Domain is required",
            "domain_not_found_or_not_lb": "Domain not found or not in WAF + Load Balancer mode",
            "waf_exc_path_required": "Path pattern is required",
            "waf_exc_fields_required": "At least 1 field name is required",
            "waf_exc_invalid_tag": "Invalid tag/category name",
            "waf_exc_invalid_field": "Invalid field name: {field}",
            "waf_exc_invalid_pattern": "Invalid path pattern (regex): {err}",
            "waf_exc_added": "Exception added and applied",
            "waf_exc_invalid_id": "Invalid exception ID",
            "waf_exc_not_found": "Exception not found",
            "waf_exc_removed": "Exception removed and applied",
            "cc_waf_autoblock_not_enabled": "Neither CC Defense nor WAF Auto-Block is enabled for this domain",
            "interval_must_be_number": "Interval must be a number",
            "interval_unknown": "Unknown interval: {value}",
            "php_config_read_failed": "Failed to read PHP configuration from the FrankenPHP binary",
            "memory_limit_invalid": "Invalid memory_limit (e.g. 256M, 1G, -1)",
            "size_value_invalid": "{key} is invalid (e.g. 20M, 512K)",
            "seconds_value_invalid": "{key} must be a number (seconds), -1 = unlimited",
            "seconds_range_invalid": "{key} must be between -1 and 86400",
            "timezone_invalid": "Invalid date.timezone (e.g. Asia/Jakarta, UTC)",
            "display_errors_invalid": "display_errors must be On or Off",
            "no_changes_submitted": "No changes submitted",
            "wrapper_created_but_failed": "Wrapper created but failed to run: {detail}",
            "no_ip_over_threshold": "No IP currently exceeds the threshold",
            "ip_auto_blocked": "{count} IP(s) automatically blocked ({detail})",
            "no_autoblock_to_clear": "No auto-blocked IPs to clear",
            "autoblock_cleared": "{count} auto-blocked IP(s) cleared",
            "ip_required": "IP address is required",
            "ip_not_in_blacklist": "{ip} is not on the blacklist",
            "ip_unblocked": "{ip} removed from the blacklist",
            "log_lines_processed": "{count} new log line(s) processed",
            "php_cli_wrapper_active": "The 'php' command now runs FrankenPHP's embedded PHP",
            "mode_unknown": "Unknown mode: {mode}",
            "email_format_invalid": "Invalid email format: {email}",
            "waf_engine_unknown": "Unknown WAF engine mode: {engine}",
            "paranoia_must_be_number": "Paranoia level must be a number",
            "paranoia_range": "Paranoia level must be 1-4",
            "anomaly_threshold_must_be_number": "Anomaly threshold must be a number",
            "anomaly_threshold_range": "Anomaly threshold must be 1-1000",
            "custom_rule_no_backtick": "Custom rule must not contain a backtick character (`)",
            "custom_rule_id_reserved": "Rule IDs 900000-900999 are used internally by OWASP CRS & this system (900500) - use a different ID, >= 1000000 recommended, to avoid a silent WAF conflict",
            "upload_filter_mode_unknown": "Unknown upload filter mode: {mode}",
            "upload_filter_empty_list": "Upload filter is enabled but the extension/MIME list is still empty",
            "cc_threshold_must_be_number": "CC Defense: threshold must be a number",
            "cc_threshold_range": "CC Defense: threshold must be 5-100000",
            "cc_window_must_be_number": "CC Defense: window must be a number",
            "cc_window_range": "CC Defense: window must be 5-3600 seconds",
            "autoblock_threshold_must_be_number": "WAF Auto-Block: threshold must be a number",
            "autoblock_threshold_range": "WAF Auto-Block: threshold must be 2-1000",
            "autoblock_window_must_be_number": "WAF Auto-Block: window must be a number",
            "autoblock_window_range": "WAF Auto-Block: window must be 1-1440 minutes",
            "lb_backend_required": "At least 1 backend server (host:port format) is required for load balancer mode",
            "lb_policy_unknown": "Unknown LB policy: {policy}",
            "health_path_must_start_slash": "Health check path must start with /",
            "health_interval_must_be_number": "Health check interval must be a number",
            "health_interval_range": "Health check interval must be 5-3600 seconds",
            "worker_script_required": "Worker script path is required when worker mode is enabled",
            "worker_script_must_be_absolute": "Worker script path must be absolute (start with /)",
            "worker_script_must_be_php": "Worker script must be a .php file",
            "worker_script_not_found": "Worker script file not found: {path}",
            "worker_num_must_be_number": "Number of workers must be a number",
            "worker_num_range": "Number of workers must be 1-64",
            "worker_env_format_invalid": "Invalid worker env format (must be KEY=VALUE): {value}",
            "worker_env_key_invalid": "Invalid env var name (letters/numbers/underscore, cannot start with a number): {value}",
            "worker_env_value_empty": "Env var {key} value cannot be empty",
            "worker_type_unknown": "Unknown worker type: {value}",
            "worker_port_unavailable": "No free port available for the standalone worker (range 9100-9999 all in use)",
            "ip_force_https_unsafe": "Force HTTPS (HSTS) cannot be enabled for an IP address - it uses a self-signed certificate (not trusted by browsers by default), and HSTS combined with an untrusted cert can lock browsers out of this site for up to a year with no way to bypass it. Turn off Force HTTPS first.",
            "backend_format_invalid": "Invalid backend format (must be host:port): {value}",
            "backend_scheme_not_allowed": "Do not write the scheme in the backend address ({value}) - use host:port, and turn on \"Backend speaks HTTPS/TLS\" below if the backend listens with TLS.",
            "basic_auth_users_invalid": "Invalid Basic Auth credential list",
            "basic_auth_username_invalid": "Invalid Basic Auth username (letters, numbers, . _ - @ only): {value}",
            "basic_auth_username_duplicate": "Duplicate Basic Auth username: {value}",
            "basic_auth_password_short": "Basic Auth password must be at least {n} characters",
            "basic_auth_password_newline": "Basic Auth password cannot contain a line break",
            "basic_auth_password_required": "Set a password for Basic Auth user {value}",
            "basic_auth_hash_failed": "Could not hash the Basic Auth password: {detail}",
            "basic_auth_path_invalid": "Invalid Basic Auth path (e.g. /admin or /admin*): {value}",
            "basic_auth_needs_user": "Basic Auth is enabled but no user is defined - the site would be closed to everyone, including you",
            "bypass_path_must_start_slash": "WAF bypass path must start with / : {value}",
            "bypass_path_invalid": "Invalid WAF bypass path (letters, numbers, . _ - / only, no query string): {value}",
            "geoip_download_failed": "Could not download the GeoIP database ({files}). Check the server's outbound internet access and try again.",
            "geoip_import_empty": "The GeoIP file was downloaded but no ranges could be read from it - the file looks unusable.",
            "geoip_refreshed": "GeoIP database loaded ({ranges} ranges). {resolved} already-recorded attacker IP(s) now resolve to a country.",
            "backend_sni_invalid": "Invalid TLS server name (must be a domain): {value}",
            "ip_cidr_invalid": "Invalid IP/CIDR format: {value}",
            "http_method_unsupported": "Unsupported HTTP method: {value}",
            "upload_filter_entry_invalid": "Invalid entry: '{value}' (must be an extension like 'php' or a MIME type like 'image/jpeg')",
            "config_invalid_not_applied": "Invalid configuration, changes NOT applied: {detail}",
            "config_busy": "Another configuration change is still running. Nothing was changed - try again in a moment.",
            "config_unreadable": "config.json exists but cannot be parsed. Nothing was changed - saving now would wipe every site. Restore it from a backup first.",
            "caddyfile_drift": "The Caddyfile was edited outside this plugin, changes NOT applied (saving would erase those edits). Not in config.json: {extra}. Missing from the file: {missing}. A copy was kept at {backup}. Register the sites through the panel or the CLI, then resolve the drift.",
            "drift_none": "No manual edits found - the Caddyfile matches what this plugin wrote.",
            "drift_resolved": "Manual edits discarded (copy kept at {backup}); the Caddyfile was rebuilt from config.json.",
            "drift_confirm_required": "Pass confirm=1 to discard the manual edits.",
            "body_size_invalid": "Invalid max body size: {value} (examples: 5MB, 512KB)",
            "tls_file_not_found": "TLS file not found: {path}",
            "root_redirect_invalid": "Invalid root redirect path: {value}",
            "site_added": "Domain {domain} added. Caddy will automatically request a Let's Encrypt certificate (make sure this domain's DNS already points to the server & ports 80/443 are open).",
            "site_added_ip": "IP {domain} added. HTTPS uses a self-signed certificate (browsers will show an untrusted-certificate warning until you install the Caddy root CA, or just use HTTP).",
            "site_removed": "Domain {domain} removed from FrankenPHP (files in the document root were not deleted)",
            "no_log_for_domain": "(no log for this domain yet - it hasn't received any requests)",
            "config_saved_restarted": "Configuration saved, service restarted",
            "domain_config_updated": "Configuration for domain {domain} updated & service restarted",
            "site_stopped": "Domain {domain} stopped (other domains keep running)",
            "site_started": "Domain {domain} started",
            "site_already_stopped": "Domain {domain} is already stopped",
            "site_already_started": "Domain {domain} is already running",
            "site_stopped_response": "This site has been stopped from the panel.",
            "php_config_saved_restarted": "PHP configuration saved, service restarted",
            "lang_invalid": "Unknown language: {lang}",
            "lang_saved": "Language saved",
        },
        "id": {
            "not_installed": "FrankenPHP belum terinstall",
            "already_installed": "FrankenPHP sudah terinstall",
            "gh_token_too_short": "Token tidak valid (terlalu pendek)",
            "gh_token_saved": "Token GitHub disimpan",
            "gh_token_removed": "Token GitHub dihapus",
            "spc_version_invalid": "Format versi static-php-cli tidak valid (contoh: 2.8.5)",
            "spc_refresh_fetch_failed": "Gagal mengambil/parse config/ext.json untuk versi {version} - cek apakah tag rilis tsb benar-benar ada di static-php-cli",
            "spc_refresh_too_few": "Hasil terlalu sedikit ({count} extension) - kemungkinan URL/versi salah, tidak diterapkan",
            "spc_refresh_success": "Daftar extension diperbarui ke static-php-cli {version} ({count} extension total)",
            "spc_refresh_added": ". Baru: {list}",
            "spc_refresh_removed": ". Hilang: {list}",
            "more_suffix": " dst",
            "php_version_invalid": "Format versi PHP tidak valid (contoh: 8.2 atau 8.2.28)",
            "pick_min_1_ext": "Pilih minimal 1 extension",
            "unknown_extensions": "Extension tidak dikenal: {list}",
            "conflicting_extensions": "Extension bentrok: {hook} sudah menyediakan {pdo} - static-php-cli tidak mengizinkan keduanya aktif bersamaan. Hapus {pdo} dari daftar (atau nonaktifkan {hook}) lalu coba lagi.",
            "custom_build_started": "Build custom dimulai di background (bisa 15-40+ menit, static-php-cli {spc_version}) - aman ditinggal, progress juga muncul di menu Task aaPanel",
            "unknown_php_version_choice": "Pilihan versi PHP tidak dikenal: {version}",
            "internal_release_tag_invalid": "Tag rilis internal tidak valid",
            "install_started": "Instalasi dimulai di background - aman ditinggal, progress juga muncul di menu Task aaPanel",
            "rebuild_started": "Rebuild dimulai di background (bisa 15-40+ menit, static-php-cli {spc_version}). Binary yang sekarang tetap melayani sampai binary baru selesai dibangun dan lolos verifikasi; konfigurasi situs & systemd tidak disentuh",
            "not_installed": "FrankenPHP belum terinstall - pakai menu Install dulu",
            "read_installed_ext_failed": "Gagal membaca daftar extension dari binary yang terpasang",
            "uninstalled": "FrankenPHP telah dihapus",
            "port_invalid": "Port tidak valid",
            "port_range": "Port harus di antara 1-65535",
            "root_dir_not_found": "Direktori root tidak ditemukan: {root}",
            "port_in_use": "Port {port} sudah dipakai proses lain",
            "domain_format_invalid": "Format domain tidak valid: {domain}",
            "domain_already_registered": "Domain {domain} sudah terdaftar",
            "domain_not_found": "Domain {domain} tidak ditemukan",
            "domain_required": "Domain wajib diisi",
            "domain_not_found_or_not_lb": "Domain tidak ditemukan atau bukan mode WAF + Load Balancer",
            "waf_exc_path_required": "Path pattern wajib diisi",
            "waf_exc_fields_required": "Minimal 1 nama field wajib diisi",
            "waf_exc_invalid_tag": "Nama tag/kategori tidak valid",
            "waf_exc_invalid_field": "Nama field tidak valid: {field}",
            "waf_exc_invalid_pattern": "Path pattern (regex) tidak valid: {err}",
            "waf_exc_added": "Exception berhasil ditambahkan dan diterapkan",
            "waf_exc_invalid_id": "ID exception tidak valid",
            "waf_exc_not_found": "Exception tidak ditemukan",
            "waf_exc_removed": "Exception berhasil dihapus dan diterapkan",
            "cc_waf_autoblock_not_enabled": "CC Defense maupun WAF Auto-Block belum diaktifkan untuk domain ini",
            "interval_must_be_number": "Interval harus angka",
            "interval_unknown": "Interval tidak dikenal: {value}",
            "php_config_read_failed": "Gagal membaca konfigurasi PHP dari binary FrankenPHP",
            "memory_limit_invalid": "memory_limit tidak valid (contoh: 256M, 1G, -1)",
            "size_value_invalid": "{key} tidak valid (contoh: 20M, 512K)",
            "seconds_value_invalid": "{key} harus angka (detik), -1 = unlimited",
            "seconds_range_invalid": "{key} harus antara -1 sampai 86400",
            "timezone_invalid": "date.timezone tidak valid (contoh: Asia/Jakarta, UTC)",
            "display_errors_invalid": "display_errors harus On atau Off",
            "no_changes_submitted": "Tidak ada perubahan dikirim",
            "wrapper_created_but_failed": "Wrapper dibuat tapi gagal dijalankan: {detail}",
            "no_ip_over_threshold": "Tidak ada IP yang melebihi threshold saat ini",
            "ip_auto_blocked": "{count} IP diblokir otomatis ({detail})",
            "no_autoblock_to_clear": "Tidak ada IP auto-block untuk dibersihkan",
            "autoblock_cleared": "{count} IP auto-block dibersihkan",
            "ip_required": "Alamat IP wajib diisi",
            "ip_not_in_blacklist": "{ip} tidak ada di blacklist",
            "ip_unblocked": "{ip} dikeluarkan dari blacklist",
            "log_lines_processed": "{count} baris log baru diproses",
            "php_cli_wrapper_active": "Command 'php' sekarang menjalankan PHP embedded FrankenPHP",
            "mode_unknown": "Mode tidak dikenal: {mode}",
            "email_format_invalid": "Format email tidak valid: {email}",
            "waf_engine_unknown": "Mode WAF engine tidak dikenal: {engine}",
            "paranoia_must_be_number": "Paranoia level harus angka",
            "paranoia_range": "Paranoia level harus 1-4",
            "anomaly_threshold_must_be_number": "Anomaly threshold harus angka",
            "anomaly_threshold_range": "Anomaly threshold harus 1-1000",
            "custom_rule_no_backtick": "Custom rule tidak boleh mengandung karakter backtick (`)",
            "custom_rule_id_reserved": "ID rule 900000-900999 dipakai internal oleh OWASP CRS & sistem ini (900500) - pakai ID lain, disarankan >= 1000000, supaya tidak bentrok dan WAF gagal diam-diam",
            "upload_filter_mode_unknown": "Mode filter upload tidak dikenal: {mode}",
            "upload_filter_empty_list": "Filter upload aktif tapi daftar ekstensi/MIME masih kosong",
            "cc_threshold_must_be_number": "CC Defense: threshold harus angka",
            "cc_threshold_range": "CC Defense: threshold harus 5-100000",
            "cc_window_must_be_number": "CC Defense: window harus angka",
            "cc_window_range": "CC Defense: window harus 5-3600 detik",
            "autoblock_threshold_must_be_number": "WAF Auto-Block: threshold harus angka",
            "autoblock_threshold_range": "WAF Auto-Block: threshold harus 2-1000",
            "autoblock_window_must_be_number": "WAF Auto-Block: window harus angka",
            "autoblock_window_range": "WAF Auto-Block: window harus 1-1440 menit",
            "lb_backend_required": "Minimal 1 backend server (format host:port) wajib diisi untuk mode load balancer",
            "lb_policy_unknown": "LB policy tidak dikenal: {policy}",
            "health_path_must_start_slash": "Health check path harus diawali /",
            "health_interval_must_be_number": "Health check interval harus angka",
            "health_interval_range": "Health check interval harus 5-3600 detik",
            "worker_script_required": "Path worker script wajib diisi kalau worker mode diaktifkan",
            "worker_script_must_be_absolute": "Path worker script harus absolut (diawali /)",
            "worker_script_must_be_php": "Worker script harus file .php",
            "worker_script_not_found": "File worker script tidak ditemukan: {path}",
            "worker_num_must_be_number": "Jumlah worker harus angka",
            "worker_num_range": "Jumlah worker harus 1-64",
            "worker_env_format_invalid": "Format env worker tidak valid (harus KEY=VALUE): {value}",
            "worker_env_key_invalid": "Nama env var tidak valid (huruf/angka/underscore, tidak boleh diawali angka): {value}",
            "worker_env_value_empty": "Value env var {key} tidak boleh kosong",
            "worker_type_unknown": "Tipe worker tidak dikenal: {value}",
            "worker_port_unavailable": "Tidak ada port kosong buat worker standalone (range 9100-9999 semua terpakai)",
            "ip_force_https_unsafe": "Force HTTPS (HSTS) tidak bisa diaktifkan buat alamat IP - IP pakai sertifikat self-signed (default tidak dipercaya browser), dan HSTS dikombinasikan cert tidak terpercaya bisa mengunci browser dari situs ini sampai 1 tahun tanpa cara skip. Matikan Force HTTPS dulu.",
            "backend_format_invalid": "Format backend tidak valid (harus host:port): {value}",
            "backend_scheme_not_allowed": "Jangan tulis skema di alamat backend ({value}) - isi host:port saja, lalu nyalakan \"Backend bicara HTTPS/TLS\" di bawah kalau backend-nya mendengarkan dengan TLS.",
            "basic_auth_users_invalid": "Daftar kredensial Basic Auth tidak valid",
            "basic_auth_username_invalid": "Username Basic Auth tidak valid (hanya huruf, angka, . _ - @): {value}",
            "basic_auth_username_duplicate": "Username Basic Auth ganda: {value}",
            "basic_auth_password_short": "Password Basic Auth minimal {n} karakter",
            "basic_auth_password_newline": "Password Basic Auth tidak boleh mengandung ganti baris",
            "basic_auth_password_required": "Isi password untuk pemakai Basic Auth {value}",
            "basic_auth_hash_failed": "Password Basic Auth gagal di-hash: {detail}",
            "basic_auth_path_invalid": "Jalur Basic Auth tidak valid (mis. /admin atau /admin*): {value}",
            "basic_auth_needs_user": "Basic Auth dinyalakan tapi belum ada pemakainya - situsnya akan tertutup untuk semua orang, termasuk Anda",
            "bypass_path_must_start_slash": "Jalur pengecualian WAF harus diawali / : {value}",
            "bypass_path_invalid": "Jalur pengecualian WAF tidak valid (hanya huruf, angka, . _ - / dan tanpa query string): {value}",
            "geoip_download_failed": "Database GeoIP gagal diunduh ({files}). Periksa akses internet keluar dari server ini, lalu coba lagi.",
            "geoip_import_empty": "Berkas GeoIP berhasil diunduh tapi tidak ada satu pun range yang bisa dibaca - berkasnya tampak tidak terpakai.",
            "geoip_refreshed": "Database GeoIP terpasang ({ranges} range). {resolved} IP penyerang yang sudah tercatat kini ketahuan negaranya.",
            "backend_sni_invalid": "TLS server name tidak valid (harus berupa domain): {value}",
            "ip_cidr_invalid": "Format IP/CIDR tidak valid: {value}",
            "http_method_unsupported": "Method HTTP tidak didukung: {value}",
            "upload_filter_entry_invalid": "Format entry tidak valid: '{value}' (harus ekstensi seperti 'php' atau MIME type seperti 'image/jpeg')",
            "config_invalid_not_applied": "Konfigurasi tidak valid, perubahan TIDAK diterapkan: {detail}",
            "config_busy": "Perubahan konfigurasi lain masih berjalan. Tidak ada yang diubah - coba lagi sebentar.",
            "config_unreadable": "config.json ada tapi tidak bisa dibaca. Tidak ada yang diubah - menyimpan sekarang akan menghapus semua situs. Pulihkan dulu dari cadangan.",
            "caddyfile_drift": "Caddyfile diedit di luar plugin ini, perubahan TIDAK diterapkan (menyimpan akan menghapus editan itu). Tidak ada di config.json: {extra}. Hilang dari berkas: {missing}. Salinan disimpan di {backup}. Daftarkan situsnya lewat panel atau CLI, lalu selesaikan drift-nya.",
            "drift_none": "Tidak ada editan manual - Caddyfile sama dengan yang ditulis plugin ini.",
            "drift_resolved": "Editan manual dibuang (salinan di {backup}); Caddyfile dibangun ulang dari config.json.",
            "drift_confirm_required": "Kirim confirm=1 untuk membuang editan manual.",
            "body_size_invalid": "Ukuran body maksimum tidak valid: {value} (contoh: 5MB, 512KB)",
            "tls_file_not_found": "Berkas TLS tidak ditemukan: {path}",
            "root_redirect_invalid": "Path root redirect tidak valid: {value}",
            "site_added": "Domain {domain} ditambahkan. Caddy akan otomatis minta sertifikat Let's Encrypt (pastikan DNS domain ini sudah mengarah ke server & port 80/443 terbuka).",
            "site_added_ip": "IP {domain} ditambahkan. HTTPS pakai sertifikat self-signed (browser bakal nampilin peringatan cert tidak terpercaya kecuali root CA Caddy diinstall, atau pakai HTTP saja).",
            "site_removed": "Domain {domain} dihapus dari FrankenPHP (file di document root tidak dihapus)",
            "no_log_for_domain": "(belum ada log untuk domain ini - belum pernah menerima request)",
            "config_saved_restarted": "Konfigurasi disimpan, service di-restart",
            "domain_config_updated": "Konfigurasi domain {domain} diperbarui & service di-restart",
            "site_stopped": "Domain {domain} dihentikan (domain lain tetap jalan seperti biasa)",
            "site_started": "Domain {domain} dijalankan kembali",
            "site_already_stopped": "Domain {domain} memang sudah dihentikan",
            "site_already_started": "Domain {domain} memang sudah jalan",
            "site_stopped_response": "Situs ini sedang dihentikan dari panel.",
            "php_config_saved_restarted": "Konfigurasi PHP disimpan, service di-restart",
            "lang_invalid": "Bahasa tidak dikenal: {lang}",
            "lang_saved": "Bahasa disimpan",
        },
    }

    def _get_lang(self):
        if os.path.exists(self.__lang_file):
            try:
                cfg = json.loads(public.ReadFile(self.__lang_file))
                if cfg.get("lang") in self.__langs:
                    return cfg["lang"]
            except:
                pass
        return "en"

    def _t(self, key, **kwargs):
        lang = self._get_lang()
        template = self.__i18n.get(lang, {}).get(key) or self.__i18n["en"].get(key) or key
        try:
            return template.format(**kwargs)
        except Exception:
            return template

    def GetLang(self, get):
        return {"status": True, "lang": self._get_lang()}

    def SetLang(self, get):
        lang = get.lang.strip() if ('lang' in get and get.lang.strip()) else ""
        if lang not in self.__langs:
            return public.ReturnMsg(False, self._t("lang_invalid", lang=lang))
        os.makedirs(os.path.dirname(self.__lang_file), exist_ok=True)
        public.WriteFile(self.__lang_file, json.dumps({"lang": lang}))
        return public.ReturnMsg(True, self._t("lang_saved"))

    def _is_installed(self):
        return os.path.exists(self.__bin)

    def _get_version(self):
        shell = public.ExecShell(self.__bin + " version")
        out = shell[0].strip() if shell and shell[0] else ""
        return out.splitlines()[0] if out else "unknown"

    __domain_re = re.compile(r'^(?=.{1,253}$)([a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}$')
    __email_re = re.compile(r'^[^\s@{}"\']+@[^\s@{}"\']+\.[^\s@{}"\']+$')
    __backend_re = re.compile(r'^[a-zA-Z0-9.-]+:[0-9]{1,5}$')
    __modes = ("php", "waf_php", "waf_proxy")
    __lb_policies = ("round_robin", "least_conn", "ip_hash", "random", "first")

    __waf_engines = ("on", "detection")
    __paranoia_range = range(1, 5)
    __ipv4_cidr_re = re.compile(r'^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(/(\d|[12]\d|3[0-2]))?$')
    # daftar tertutup method HTTP yang bisa dipilih di UI - dipakai mentah di dalam directive
    # Coraza (SecAction/SecRule), jadi HARUS whitelist tertutup, tidak boleh free-text apa pun
    # bisa lolos ke sini (celah injeksi ke config WAF kalau divalidasi longgar).
    __http_methods = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "QUERY")
    # Format tertutup buat entry filter upload - dipakai mentah di dalam regex SecRule (ekstensi)
    # maupun ditulis ke script bash validator MIME (@inspectFile), jadi divalidasi ketat.
    __upload_filter_ext_re = re.compile(r'^[a-zA-Z0-9]{1,20}$')
    __upload_filter_mime_re = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9.+-]{0,60}/[a-zA-Z0-9][a-zA-Z0-9.+-]{0,60}$')
    __upload_filter_modes = ("blacklist", "whitelist")
    __worker_env_key_re = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
    __worker_types = ("embedded", "standalone")
    __worker_port_range = (9100, 9999)

    def _is_ipv4_address(self, s):
        """True kalau `s` IPv4 murni (bukan CIDR, bukan IPv6) - dipakai supaya field domain di
        form Add/Edit Domain bisa diisi IP server langsung (kalau belum ada domain terdaftar).
        IPv6 sengaja TIDAK didukung dulu - titik dua di alamatnya bikin rumit penamaan unit
        systemd worker standalone & beberapa matcher Caddy, belum sepadan dengan kebutuhan saat
        ini (kasus utamanya cuma "server belum punya domain, mau akses via IP publik dulu")."""
        try:
            ipaddress.IPv4Address(s)
            return True
        except ValueError:
            return False

    def _parse_backends(self, text):
        if not text:
            return []
        parts = re.split(r'[\s,]+', text.strip())
        backends = [p for p in parts if p]
        for b in backends:
            # Skema di alamat backend ditolak dengan pesannya sendiri. Caddy sebenarnya
            # menerima `https://host:port`, tapi bentuk itu memaksa verifikasi sertifikat -
            # dan backend TLS lokal biasanya self-signed, jadi yang didapat 502 tanpa
            # petunjuk. Satu kolom teks yang diam-diam berarti dua hal berbeda ("pakai TLS"
            # dan "verifikasi sertifikatnya") adalah kolom yang salah dipakai orang; TLS
            # diatur lewat centangnya sendiri di bawah, yang punya opsi verifikasi terpisah.
            if "://" in b:
                raise ValueError(self._t("backend_scheme_not_allowed", value=b))
            if not self.__backend_re.match(b):
                raise ValueError(self._t("backend_format_invalid", value=b))
        return backends

    # Kredensial Basic Auth. Username masuk mentah ke Caddyfile sebagai token, jadi
    # charset-nya ditutup rapat - spasi/kutip/kurung kurawal akan memecah directive-nya.
    __basic_auth_user_re = re.compile(r'^[A-Za-z0-9._@\-]{1,64}$')
    # Jalur boleh berakhir wildcard (`/admin*`), bentuk matcher path bawaan Caddy.
    __basic_auth_path_re = re.compile(r'^/[A-Za-z0-9._\-/]{0,64}\*?$')
    __basic_auth_min_password = 8

    def _hash_password(self, plaintext):
        """Hash argon2id lewat `frankenphp hash-password`, plaintext dikirim via STDIN.

        Lewat argumen perintah, kata sandinya akan terbaca siapa pun di mesin ini selama
        proses itu hidup (`ps aux`) - dan pada panel yang dipakai bersama, itu berarti
        kata sandi gerbang bocor ke sesama pengguna server hanya karena cara memanggilnya.
        """
        try:
            proc = subprocess.run(
                [self.__bin, "hash-password", "--algorithm", "argon2id"],
                # Newline penutup WAJIB: tanpa itu perintahnya berhenti dengan "Error: EOF"
                # karena ia membaca satu BARIS dari stdin, bukan sampai stream tertutup.
                input=plaintext + "\n", capture_output=True, text=True, timeout=30
            )
        except Exception as e:
            return None, str(e)
        digest = (proc.stdout or "").strip().splitlines()
        digest = digest[-1].strip() if digest else ""
        if proc.returncode != 0 or not digest.startswith("$argon2id$"):
            return None, (proc.stderr or "").strip()[:200]
        return digest, None

    def _parse_basic_auth_users(self, raw, existing_users):
        """Daftar kredensial dari form -> [{"username":..., "hash":...}].

        Kata sandi kosong pada pemakai yang SUDAH ada berarti "biarkan seperti semula".
        Tanpa aturan itu, menyunting hal lain di situs yang sama (menambah domain, ubah
        WAF) akan menghapus kredensial yang tidak pernah disentuh, dan gerbangnya
        terkunci tanpa ada yang merasa mengubahnya.
        """
        try:
            rows = json.loads(raw) if raw else []
        except Exception:
            raise ValueError(self._t("basic_auth_users_invalid"))
        if not isinstance(rows, list):
            raise ValueError(self._t("basic_auth_users_invalid"))

        known = {}
        for u in (existing_users or []):
            if u.get("username") and u.get("hash"):
                known[u["username"]] = u["hash"]

        users = []
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError(self._t("basic_auth_users_invalid"))
            username = str(row.get("username", "")).strip()
            password = str(row.get("password", "") or "")
            if not username:
                continue
            if not self.__basic_auth_user_re.match(username):
                raise ValueError(self._t("basic_auth_username_invalid", value=username))
            if username in seen:
                raise ValueError(self._t("basic_auth_username_duplicate", value=username))
            seen.add(username)

            if password:
                if len(password) < self.__basic_auth_min_password:
                    raise ValueError(self._t("basic_auth_password_short", n=self.__basic_auth_min_password))
                if "\n" in password or "\r" in password:
                    # hash-password membaca SATU baris; kata sandi bernewline akan ter-hash
                    # separuh, dan pemiliknya tidak akan pernah bisa masuk memakainya.
                    raise ValueError(self._t("basic_auth_password_newline"))
                digest, err = self._hash_password(password)
                if not digest:
                    raise ValueError(self._t("basic_auth_hash_failed", detail=err or ""))
                users.append({"username": username, "hash": digest})
            elif username in known:
                users.append({"username": username, "hash": known[username]})
            else:
                raise ValueError(self._t("basic_auth_password_required", value=username))
        return users

    def _parse_basic_auth_paths(self, text):
        if not text:
            return []
        paths = []
        for p in re.split(r'[\s,]+', text.strip()):
            if not p:
                continue
            if not self.__basic_auth_path_re.match(p):
                raise ValueError(self._t("basic_auth_path_invalid", value=p))
            paths.append(p)
        return paths

    # Prefix path yang boleh dilewatkan dari pemeriksaan CRS. Sengaja sempit: hanya
    # karakter path biasa, tanpa spasi, tanpa regex, tanpa query string.
    __waf_bypass_path_re = re.compile(r'^/[A-Za-z0-9._\-/]{0,64}$')

    def _parse_bypass_paths(self, text):
        if not text:
            return []
        parts = re.split(r'[\s,]+', text.strip())
        paths = []
        for p in parts:
            if not p:
                continue
            if not p.startswith('/'):
                raise ValueError(self._t("bypass_path_must_start_slash", value=p))
            if not self.__waf_bypass_path_re.match(p):
                raise ValueError(self._t("bypass_path_invalid", value=p))
            paths.append(p.rstrip('/') or '/')
        return paths

    def _parse_ip_list(self, text):
        if not text:
            return []
        parts = re.split(r'[\s,]+', text.strip())
        ips = [p for p in parts if p]
        for ip in ips:
            if ':' in ip:
                continue  # IPv6, validasi longgar
            m = self.__ipv4_cidr_re.match(ip)
            if not m or any(int(g) > 255 for g in m.groups()[:4]):
                raise ValueError(self._t("ip_cidr_invalid", value=ip))
        return ips

    def _parse_methods(self, text):
        if not text:
            return []
        parts = re.split(r'[\s,]+', text.strip())
        methods = sorted(set(p.upper() for p in parts if p))
        for m in methods:
            if m not in self.__http_methods:
                raise ValueError(self._t("http_method_unsupported", value=m))
        return methods

    def _parse_upload_filter_list(self, text):
        """Satu baris/entry bisa berupa ekstensi (mis. 'php', '.exe') atau MIME type
        (mis. 'image/jpeg') - dibedakan otomatis dari ada/tidaknya '/'."""
        if not text:
            return []
        parts = re.split(r'[\s,]+', text.strip())
        out = []
        for p in parts:
            if not p:
                continue
            p = p.lstrip('.').lower()
            if self.__upload_filter_ext_re.match(p) or self.__upload_filter_mime_re.match(p):
                out.append(p)
            else:
                raise ValueError(self._t("upload_filter_entry_invalid", value=p))
        return sorted(set(out))

    def _parse_worker_env(self, text):
        """Satu baris = satu env var, format KEY=VALUE (mis. APP_BASE_PATH=/www/wwwroot/x) -
        dibutuhkan worker script tertentu (mis. Laravel Octane: bootstrap.php baca APP_BASE_PATH
        dari env, biasanya otomatis di-set oleh `php artisan octane:frankenphp`, tapi TIDAK
        pernah ke-set kalau worker dipanggil langsung lewat directive `worker` Caddyfile murni
        - makanya field ini perlu ada di plugin, generik buat worker script apa pun)."""
        if not text:
            return {}
        env = {}
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            if '=' not in line:
                raise ValueError(self._t("worker_env_format_invalid", value=line))
            key, value = line.split('=', 1)
            key = key.strip()
            value = value.strip()
            if not self.__worker_env_key_re.match(key):
                raise ValueError(self._t("worker_env_key_invalid", value=key))
            if not value:
                raise ValueError(self._t("worker_env_value_empty", key=key))
            env[key] = value
        return env

    def _find_free_worker_port(self, all_sites, prefer=None, exclude_domain=None):
        """Cari port kosong buat worker standalone (proses frankenphp terpisah per-domain).
        Port yang sudah dipakai domain LAIN (worker_type=standalone) dihindari dari config kita
        sendiri, DAN dicek beneran nganggur di OS (ss -tln) - dua-duanya perlu supaya tidak
        bentrok baik dengan domain lain di plugin ini maupun proses non-plugin yang kebetulan
        pakai port itu. `prefer` = port lama yang mau dipertahankan kalau masih valid (supaya
        systemd unit/port yang sama tidak berubah tiap kali domain itu disave ulang - lebih
        stabil buat firewall/monitoring eksternal kalau ada yang mengacu ke port tsb).
        `exclude_domain` = domain yang lagi diedit sendiri, port miliknya sendiri jangan
        dianggap "sudah dipakai domain lain"."""
        used = set()
        for s in all_sites:
            if s.get("domain") == exclude_domain:
                continue
            if s.get("worker_type") == "standalone" and s.get("worker_port"):
                used.add(int(s["worker_port"]))

        def is_free(port):
            if port in used:
                return False
            check = public.ExecShell("ss -tln 2>/dev/null | grep ':%s '" % port)
            return not (check and check[0] and str(port) in check[0])

        # Port lama dipertahankan selama tidak dipakai domain LAIN. Dulu ikut dicek ke OS,
        # padahal yang sedang mendengarkan di port itu adalah worker situs ini sendiri -
        # jadi setiap simpan ulang memindahkan port-nya, kebalikan dari maksud `prefer`.
        if prefer and int(prefer) not in used:
            return int(prefer)
        start, end = self.__worker_port_range
        for port in range(start, end + 1):
            if is_free(port):
                return port
        return None

    def _worker_unit_name(self, domain):
        # domain sudah divalidasi via __domain_re (huruf/angka/dash/titik) - aman dipakai
        # langsung sebagai bagian nama unit systemd.
        return "frankenphp-worker-%s.service" % domain

    def _apply_worker_unit(self, site):
        """Generate (atau update) + enable+restart systemd unit buat worker standalone - proses
        TERPISAH dari FrankenPHP utama (`frankenphp php-server --worker=...`, listen di
        127.0.0.1:<port> lokal saja, TIDAK public), jadi restart/deploy domain ini tidak ikut
        me-restart proses FrankenPHP utama yang dipakai bareng domain lain. Domain publiknya
        sendiri di-reverse_proxy ke port ini (lihat _site_block). Restart=always + enable bikin
        proses ini otomatis pulih kalau crash maupun kalau server reboot - tanpa perlu
        supervisord terpisah, systemd yang sudah ada di server cukup."""
        domain = site["domain"]
        unit_name = self._worker_unit_name(domain)
        unit_path = "/etc/systemd/system/%s" % unit_name
        # PENTING - systemd `Environment=` motong value di spasi pertama kalau tidak di-quote
        # (KEY=VALUE utuh harus dibungkus tanda kutip, bukan cuma VALUE-nya) - kena sendiri
        # waktu testing (`Environment=FOO=bar baz` diam-diam jadi cuma `FOO=bar`, " baz" hilang).
        env_lines = "".join(
            'Environment="%s=%s"\n' % (k, v.replace("\\", "\\\\").replace('"', '\\"'))
            for k, v in (site.get("worker_env") or {}).items()
        )
        content = (
            "[Unit]\n"
            "Description=FrankenPHP worker standalone untuk %s (dikelola FrankenPHP Manager - jangan diedit manual)\n"
            "After=network.target frankenphp.service\n\n"
            "[Service]\n"
            "Type=simple\n"
            "User=www\n"
            "WorkingDirectory=%s\n"
            "%s"
            "ExecStart=%s php-server --root=%s --worker=%s,%s --listen=127.0.0.1:%s\n"
            "Restart=always\n"
            "RestartSec=2\n"
            "LimitNOFILE=1048576\n\n"
            "[Install]\n"
            "WantedBy=multi-user.target\n"
        ) % (
            domain, site["root"], env_lines, self.__bin, site["root"],
            site["worker_script"], site.get("worker_num", 4), site["worker_port"]
        )
        public.WriteFile(unit_path, content)
        public.ExecShell("systemctl daemon-reload")
        public.ExecShell("systemctl enable %s >/dev/null 2>&1" % unit_name)
        public.ExecShell("systemctl restart %s" % unit_name)

    def _remove_worker_unit(self, domain):
        unit_name = self._worker_unit_name(domain)
        public.ExecShell("systemctl disable --now %s >/dev/null 2>&1" % unit_name)
        public.ExecShell("rm -f /etc/systemd/system/%s" % unit_name)
        public.ExecShell("systemctl daemon-reload")

    def _cpu_percent(self):
        def read():
            with open('/proc/stat') as f:
                vals = list(map(int, f.readline().split()[1:8]))
            return vals[3], sum(vals)
        idle1, total1 = read()
        time.sleep(0.25)
        idle2, total2 = read()
        dt = total2 - total1
        if dt <= 0:
            return 0
        return round((1 - (idle2 - idle1) / dt) * 100, 1)

    @contextlib.contextmanager
    def _config_lock(self):
        """Kunci eksklusif untuk satu siklus baca-ubah-tulis. Reentrant dalam satu proses."""
        cls = frankenphp_main
        if not cls.__lock_thread.acquire(timeout=cls.__lock_timeout):
            raise _ConfigBusy()
        try:
            if cls.__lock_depth == 0:
                try:
                    fd = os.open(cls.__lock_file, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
                except OSError:
                    raise _ConfigBusy()
                deadline = time.time() + cls.__lock_timeout
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError:
                        if time.time() >= deadline:
                            os.close(fd)
                            raise _ConfigBusy()
                        time.sleep(0.2)
                cls.__lock_fd = fd
            cls.__lock_depth += 1
            try:
                yield
            finally:
                cls.__lock_depth -= 1
                if cls.__lock_depth == 0 and cls.__lock_fd is not None:
                    try:
                        fcntl.flock(cls.__lock_fd, fcntl.LOCK_UN)
                    finally:
                        os.close(cls.__lock_fd)
                        cls.__lock_fd = None
        finally:
            cls.__lock_thread.release()

    def _config_parse_ok(self):
        """False kalau config.json ADA tapi rusak. _get_config() mengembalikan default
        kosong pada kasus itu, dan penyimpanan berikutnya akan menulis nol situs."""
        if not os.path.exists(self.__config_file):
            return True
        try:
            with open(self.__config_file, "r", encoding="utf-8") as f:
                return isinstance(json.load(f), dict)
        except Exception:
            return False

    def _atomic_write(self, path, content):
        """Tulis lewat berkas sementara + rename, supaya pembaca tidak pernah melihat
        berkas setengah jadi dan crash di tengah tidak meninggalkan berkas terpotong."""
        tmp = "%s.tmp.%d" % (path, os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        try:
            st = os.stat(path)
            os.chown(tmp, st.st_uid, st.st_gid)
            os.chmod(tmp, st.st_mode & 0o777)
        except OSError:
            pass
        os.replace(tmp, path)

    def _save_config(self, cfg):
        if getattr(self, "_dry_run", False):
            return
        self._atomic_write(self.__config_file, json.dumps(cfg))

    @staticmethod
    def _sha256(text):
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @staticmethod
    def _caddyfile_site_addresses(content):
        """Alamat blok situs tingkat-atas (baris tanpa indentasi yang diakhiri '{')."""
        out = set()
        for line in content.splitlines():
            if not line or line[0] in " \t#}" or not line.rstrip().endswith("{"):
                continue
            addr = line.rstrip()[:-1].strip()
            if addr:
                out.update(a.strip() for a in addr.split(",") if a.strip())
        return out

    def _caddyfile_drift(self):
        """None kalau Caddyfile di disk masih buatan plugin; dict rinciannya kalau tidak.

        Dua pembanding, dan cukup salah satu cocok: (1) hash yang dicatat saat terakhir
        menulis, (2) hasil bangun ulang dari config.json yang tersimpan. (1) tahan terhadap
        upgrade plugin yang mengubah keluaran generator; (2) menutup instalasi lama yang
        belum punya catatan hash.
        """
        if not os.path.exists(self.__caddyfile):
            return None
        with open(self.__caddyfile, "r", encoding="utf-8", errors="replace") as f:
            disk = f.read()
        disk_hash = self._sha256(disk)
        try:
            with open(self.__caddyfile_hash_file, "r", encoding="utf-8") as f:
                if f.read().strip() == disk_hash:
                    return None
        except Exception:
            pass
        cfg = self._get_config()
        expected = self._build_caddyfile_content(cfg.get("sites", []), cfg.get("port", 8080), cfg.get("root"))
        if expected == disk:
            return None
        on_disk = self._caddyfile_site_addresses(disk)
        managed = self._caddyfile_site_addresses(expected)
        return {
            "hash": disk_hash,
            "unmanaged": sorted(on_disk - managed),
            "missing": sorted(managed - on_disk),
            "backup": "%s.unmanaged-%s" % (self.__caddyfile, disk_hash[:12]),
            "_disk": disk,
            "_expected": expected,
        }

    def _drift_for_ui(self):
        try:
            d = self._caddyfile_drift()
        except Exception:
            return None
        if not d:
            return None
        return {k: v for k, v in d.items() if not k.startswith("_")}

    def _get_config(self):
        default = {"port": 8080, "root": self.__install_dir + "/www/public", "sites": [], "stats_scan_minutes": 5}
        if not os.path.exists(self.__config_file):
            return default
        try:
            cfg = json.loads(public.ReadFile(self.__config_file))
        except:
            return default

        # migrasi dari format lama (single domain di top-level) ke sites[]
        if "sites" not in cfg and cfg.get("domain"):
            cfg["sites"] = [{"domain": cfg["domain"], "root": cfg.get("root", default["root"]), "email": cfg.get("email", "")}]
            cfg.pop("domain", None)
            cfg.pop("email", None)
            self._save_config(cfg)

        default.update(cfg)
        if not default.get("sites"):
            default["sites"] = []
        return default

    # ---- statistik website (SQLite) ----

    def _stats_db(self, import_geoip=True):
        """Buka koneksi ke SQLite stats DB, buat skema kalau belum ada. Retensi data tidak
        dibatasi (sesuai keputusan pemilik server) - tidak ada auto-cleanup baris lama.

        `import_geoip=False` dipakai RefreshGeoipDatabase, yang toh akan mengimpor ulang
        dari nol - tanpa itu CSV-nya diimpor dua kali berturut-turut."""
        os.makedirs(os.path.dirname(self.__stats_db_file), exist_ok=True)
        conn = sqlite3.connect(self.__stats_db_file, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS hourly_stats (
                domain TEXT NOT NULL,
                hour_ts INTEGER NOT NULL,
                requests INTEGER DEFAULT 0,
                bytes_total INTEGER DEFAULT 0,
                duration_sum REAL DEFAULT 0,
                duration_count INTEGER DEFAULT 0,
                status_2xx INTEGER DEFAULT 0,
                status_3xx INTEGER DEFAULT 0,
                status_4xx INTEGER DEFAULT 0,
                status_5xx INTEGER DEFAULT 0,
                PRIMARY KEY (domain, hour_ts)
            );
            CREATE TABLE IF NOT EXISTS daily_ips (
                domain TEXT NOT NULL,
                day TEXT NOT NULL,
                ip TEXT NOT NULL,
                PRIMARY KEY (domain, day, ip)
            );
            CREATE TABLE IF NOT EXISTS daily_dim_counts (
                domain TEXT NOT NULL,
                day TEXT NOT NULL,
                dim TEXT NOT NULL,
                value TEXT NOT NULL,
                count INTEGER DEFAULT 0,
                PRIMARY KEY (domain, day, dim, value)
            );
            CREATE TABLE IF NOT EXISTS response_time_buckets (
                domain TEXT NOT NULL,
                day TEXT NOT NULL,
                bucket TEXT NOT NULL,
                count INTEGER DEFAULT 0,
                PRIMARY KEY (domain, day, bucket)
            );
            CREATE TABLE IF NOT EXISTS log_offsets (
                domain TEXT PRIMARY KEY,
                file_inode INTEGER,
                byte_offset INTEGER
            );
            CREATE TABLE IF NOT EXISTS geoip_ranges_v4 (
                start_ip INTEGER NOT NULL,
                end_ip INTEGER NOT NULL,
                country TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS geoip_ranges_v6 (
                start_ip TEXT NOT NULL,
                end_ip TEXT NOT NULL,
                country TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS waf_events (
                unique_id TEXT PRIMARY KEY,
                ts REAL NOT NULL,
                domain TEXT NOT NULL,
                client_ip TEXT NOT NULL,
                country TEXT,
                uri TEXT,
                category TEXT,
                rule_id TEXT,
                message TEXT,
                severity TEXT,
                score TEXT
            );
            CREATE TABLE IF NOT EXISTS request_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                domain TEXT NOT NULL,
                ts REAL NOT NULL,
                client_ip TEXT,
                method TEXT,
                uri TEXT,
                status INTEGER,
                size INTEGER,
                duration REAL,
                user_agent TEXT,
                referer TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_hourly_domain_ts ON hourly_stats(domain, hour_ts);
            CREATE INDEX IF NOT EXISTS idx_dim_domain_day ON daily_dim_counts(domain, day, dim);
            CREATE INDEX IF NOT EXISTS idx_geoip_v4_start ON geoip_ranges_v4(start_ip);
            CREATE INDEX IF NOT EXISTS idx_geoip_v6_start ON geoip_ranges_v6(start_ip);
            CREATE INDEX IF NOT EXISTS idx_waf_events_domain_ts ON waf_events(domain, ts);
            CREATE INDEX IF NOT EXISTS idx_waf_events_country_ts ON waf_events(country, ts);
            CREATE INDEX IF NOT EXISTS idx_request_log_domain_ts ON request_log(domain, ts);
            CREATE INDEX IF NOT EXISTS idx_request_log_status ON request_log(domain, status, ts);
        """)
        if import_geoip and not self._geoip_loaded(conn):
            self._import_geoip_csv(conn)
            # Impor yang akhirnya berhasil ikut memperbaiki event yang telanjur tersimpan
            # tanpa negara, bukan hanya melayani event berikutnya.
            if self._geoip_loaded(conn):
                self._backfill_event_countries(conn)
        return conn

    def _geoip_loaded(self, conn):
        return conn.execute("SELECT COUNT(*) FROM geoip_ranges_v4").fetchone()[0] > 0

    def _backfill_event_countries(self, conn):
        """Isi kolom country pada waf_events yang masih NULL, memakai tabel GeoIP sekarang.

        Wajib ada karena collector hanya menyentuh baris log BARU (posisinya disimpan di
        log_offsets) - event yang telanjur tersimpan saat database GeoIP belum terpasang
        tidak akan pernah dikunjunginya lagi. Tanpa backfill, memperbaiki GeoIP tidak
        memperbaiki apa pun yang sudah terjadi: peta serangan tetap kosong sampai ada
        serangan baru, dan periode yang sudah tercatat hilang diam-diam dari peta selamanya.
        """
        rows = conn.execute("SELECT DISTINCT client_ip FROM waf_events WHERE country IS NULL").fetchall()
        resolved = 0
        for (ip,) in rows:
            country = self._geoip_country(conn, ip)
            if not country:
                continue
            conn.execute("UPDATE waf_events SET country=? WHERE client_ip=? AND country IS NULL", (country, ip))
            resolved += 1
        if resolved:
            conn.commit()
        return resolved

    def _download_geoip_csv(self):
        """Ambil ulang CSV DB-IP (CC BY 4.0) yang normalnya diunduh install.sh.

        Unduhannya bisa gagal saat instalasi (jaringan, GitHub sedang tidak bisa dijangkau)
        dan kegagalan itu sengaja tidak menghentikan instalasi - tapi sampai sekarang juga
        tidak ada jalan memperbaikinya dari panel, jadi peta serangan tinggal kosong
        selamanya tanpa penjelasan.
        """
        os.makedirs(self.__geoip_dir, exist_ok=True)
        sources = (
            (self.__geoip_csv_v4, "dbip-country-ipv4.csv"),
            (self.__geoip_csv_v6, "dbip-country-ipv6.csv"),
        )
        failed = []
        for target, name in sources:
            tmp = target + ".tmp"
            public.ExecShell(
                "curl -sL --fail --max-time 180 -o '%s' 'https://raw.githubusercontent.com/sapics/ip-location-db/main/dbip-country/%s'"
                % (tmp, name)
            )
            # Berkas lama TIDAK ditimpa sebelum unduhan terbukti utuh; unduhan setengah jadi
            # yang menggantikan database yang bekerja adalah kerusakan, bukan pembaruan.
            if os.path.exists(tmp) and os.path.getsize(tmp) > 0:
                os.replace(tmp, target)
            else:
                if os.path.exists(tmp):
                    os.remove(tmp)
                failed.append(name)
        return failed

    def RefreshGeoipDatabase(self, get):
        """Unduh ulang + impor ulang database GeoIP, lalu perbaiki event yang sudah tercatat."""
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))

        failed = self._download_geoip_csv()
        if not os.path.exists(self.__geoip_csv_v4):
            return public.ReturnMsg(False, self._t("geoip_download_failed", files=", ".join(failed)))

        conn = self._stats_db(import_geoip=False)
        try:
            conn.execute("DELETE FROM geoip_ranges_v4")
            conn.execute("DELETE FROM geoip_ranges_v6")
            conn.commit()
            self._import_geoip_csv(conn)
            ranges = conn.execute("SELECT COUNT(*) FROM geoip_ranges_v4").fetchone()[0]
            ranges += conn.execute("SELECT COUNT(*) FROM geoip_ranges_v6").fetchone()[0]
            resolved = self._backfill_event_countries(conn)
        finally:
            conn.close()

        if not ranges:
            return public.ReturnMsg(False, self._t("geoip_import_empty"))
        return public.ReturnMsg(True, self._t("geoip_refreshed", ranges=ranges, resolved=resolved))

    def _import_geoip_csv(self, conn):
        """Import CSV DB-IP (IPv4/IPv6 -> negara) ke tabel geoip_ranges_v4/v6. Sekali jalan
        (dicek kosong-tidaknya oleh _stats_db), berjalan ~beberapa detik untuk ~700rb baris."""
        if os.path.exists(self.__geoip_csv_v4):
            batch = []
            with open(self.__geoip_csv_v4, 'r', errors='replace') as f:
                for line in f:
                    parts = line.strip().split(',')
                    if len(parts) != 3:
                        continue
                    try:
                        start_int = self._ipv4_to_int(parts[0])
                        end_int = self._ipv4_to_int(parts[1])
                    except:
                        continue
                    batch.append((start_int, end_int, parts[2]))
                    if len(batch) >= 20000:
                        conn.executemany("INSERT INTO geoip_ranges_v4 (start_ip,end_ip,country) VALUES (?,?,?)", batch)
                        batch = []
            if batch:
                conn.executemany("INSERT INTO geoip_ranges_v4 (start_ip,end_ip,country) VALUES (?,?,?)", batch)
        if os.path.exists(self.__geoip_csv_v6):
            batch = []
            with open(self.__geoip_csv_v6, 'r', errors='replace') as f:
                for line in f:
                    parts = line.strip().split(',')
                    if len(parts) != 3:
                        continue
                    try:
                        start_hex = self._ipv6_to_hex(parts[0])
                        end_hex = self._ipv6_to_hex(parts[1])
                    except:
                        continue
                    batch.append((start_hex, end_hex, parts[2]))
                    if len(batch) >= 20000:
                        conn.executemany("INSERT INTO geoip_ranges_v6 (start_ip,end_ip,country) VALUES (?,?,?)", batch)
                        batch = []
            if batch:
                conn.executemany("INSERT INTO geoip_ranges_v6 (start_ip,end_ip,country) VALUES (?,?,?)", batch)
        conn.commit()

    def _ipv4_to_int(self, ip):
        parts = ip.split('.')
        if len(parts) != 4:
            raise ValueError("bukan IPv4")
        return (int(parts[0]) << 24) + (int(parts[1]) << 16) + (int(parts[2]) << 8) + int(parts[3])

    def _ipv6_to_hex(self, ip):
        return socket.inet_pton(socket.AF_INET6, ip).hex()

    def _geoip_country(self, conn, ip):
        """Lookup negara dari IP pakai tabel geoip_ranges_v4/v6 (binary-search via index
        start_ip, verifikasi end_ip). Return kode negara 2-huruf atau None kalau tidak ketemu."""
        if not ip:
            return None
        try:
            if ':' in ip:
                key = self._ipv6_to_hex(ip)
                row = conn.execute(
                    "SELECT country, end_ip FROM geoip_ranges_v6 WHERE start_ip <= ? ORDER BY start_ip DESC LIMIT 1",
                    (key,)
                ).fetchone()
            else:
                key = self._ipv4_to_int(ip)
                row = conn.execute(
                    "SELECT country, end_ip FROM geoip_ranges_v4 WHERE start_ip <= ? ORDER BY start_ip DESC LIMIT 1",
                    (key,)
                ).fetchone()
        except:
            return None
        if not row:
            return None
        country, end_ip = row
        if end_ip < key:
            return None
        return country

    def _write_upload_mime_script(self, domain, mode, mimes):
        """Generate script bash validator buat Coraza @inspectFile - dipanggil per file upload
        dengan path temp file sebagai argv[1], deteksi MIME asli via `file --mime-type` (bukan
        header Content-Type dari client yang gampang dipalsukan).

        PENTING (perilaku Coraza @inspectFile, sudah dicek ke source-nya): script HARUS selalu
        exit 0 - kalau exit code != 0/proses gagal/timeout, Coraza menganggap "tidak match" alias
        FILE DILOLOSKAN (fail-open), apa pun isi stdout-nya. Sinyal blokir/izin murni dari stdout:
        - baris pertama diawali '1' -> diizinkan (tidak match -> tidak diblokir)
        - baris pertama TIDAK diawali '1' (termasuk output kosong yang bermasalah) -> diblokir
        Makanya tiap cabang logic di bawah selalu diakhiri `exit 0` secara eksplisit.
        """
        scripts_dir = self.__install_dir + "/waf-scripts"
        if not os.path.isdir(scripts_dir):
            os.makedirs(scripts_dir)
        script_path = scripts_dir + "/" + domain + "-mime-check.sh"
        mime_list_str = " ".join(mimes)

        if mode == "whitelist":
            logic = (
                'for m in %s; do\n'
                '    if [ "$mime" == "$m" ]; then echo "1"; exit 0; fi\n'
                'done\n'
                'echo "0 mime type tidak ada di whitelist: $mime"\n'
                'exit 0\n'
            ) % mime_list_str
        else:
            logic = (
                'for m in %s; do\n'
                '    if [ "$mime" == "$m" ]; then echo "0 mime type diblokir (blacklist): $mime"; exit 0; fi\n'
                'done\n'
                'echo "1"\n'
                'exit 0\n'
            ) % mime_list_str

        content = (
            "#!/bin/bash\n"
            "# Auto-generated oleh FrankenPHP Manager - JANGAN diedit manual, akan ditimpa tiap\n"
            "# domain ini disimpan ulang. Domain: %s | Mode: %s\n"
            "mime=$(file --mime-type -b \"$1\" 2>/dev/null)\n"
            "%s"
        ) % (domain, mode, logic)

        public.WriteFile(script_path, content)
        os.chmod(script_path, 0o755)
        return script_path

    def _waf_block(self, engine, paranoia, threshold, custom_rules, whitelist, blacklist, allowed_methods=None,
                    upload_filter_mode=None, upload_filter_list=None, domain=None, bypass_paths=None):
        # PENTING - urutan directive di bawah ini sudah diverifikasi empiris satu-satu ke
        # binary Coraza asli, JANGAN diubah tanpa test ulang pakai curl:
        # 1. id SecAction tuning HARUS bukan 900000 (dipakai internal crs-setup.conf.example,
        #    bentrok id bikin blocking gagal total secara diam-diam - tetap terdeteksi/skor
        #    jalan tapi actual "deny" tidak pernah terpicu). Dipakai 900500 (paranoia/threshold)
        #    & 900200 (allowed_methods).
        # 2. SecRuleEngine HARUS di paling akhir (setelah Include owasp_crs/*.conf) - taruh
        #    di awal membuat coraza.conf-recommended/crs-setup meng-override balik ke
        #    DetectionOnly, WAF jadi silent-fail (terdeteksi tapi tidak blokir).
        # 3. Rule apa pun yang pakai actions disruptive (deny) HARUS ditaruh SETELAH
        #    SecRuleEngine On, kalau tidak actionnya diam-diam tidak dieksekusi meski rule
        #    match (ini kenapa blacklist & custom_rules ditaruh di akhir). Pengecualian yang
        #    sudah diverifikasi empiris (curl langsung, bukan cuma baca kode): override rule
        #    920650/920651 di bawah TETAP jalan meski ditaruh SEBELUM SecRuleEngine On, karena
        #    keduanya cuma menggantikan definisi rule bawaan CRS (bukan rule baru independen)
        #    sebelum CRS selesai di-Include - jangan pindah ke akhir tanpa test ulang.
        # 4. Whitelist (ctl:ruleEngine=Off) justru HARUS di paling AWAL, sebelum semua
        #    include, supaya request dari IP whitelist skip WAF sepenuhnya sebelum sempat
        #    dievaluasi rule apa pun.
        engine_directive = "SecRuleEngine On" if engine != "detection" else "SecRuleEngine DetectionOnly"

        whitelist_rule = ""
        if whitelist:
            whitelist_rule = 'SecRule REMOTE_ADDR "@ipMatch %s" "id:900400,phase:1,pass,nolog,ctl:ruleEngine=Off"\n' % ",".join(whitelist)

        # Jalur yang dilewatkan dari CRS. Alasannya bukan kemalasan menyetel rule: panel
        # administrasi memang BERTUGAS mengirim SQL, perintah shell, path berkas, dan
        # password - persis bentuk yang dicari CRS. Menaruhnya di belakang CRS berarti
        # aliran false positive yang tak pernah habis (manajer PostgreSQL aaPanel kena
        # 942340 "SQL auth bypass" dan 942431 "terlalu banyak karakter khusus" hanya karena
        # password-nya kuat, 15 Agustus 2026), dan tiap kali begitu auto-block ikut mendekat.
        # Yang dilewatkan HANYA prefix yang disebut; jalur lain tetap diperiksa penuh,
        # sehingga pemindai yang mengetuk /.env atau /wp-login.php tetap tertahan.
        bypass_rule = ""
        if bypass_paths:
            # Segmen `/apsess_<token>` di depan adalah sisipan sesi milik aaPanel sendiri -
            # URL yang sama muncul dengan dan tanpa segmen itu, jadi keduanya harus cocok.
            alternatives = "|".join(re.escape(p) for p in bypass_paths)
            bypass_rule = (
                'SecRule REQUEST_URI "@rx ^(?:/apsess_[A-Za-z0-9_-]+)?(?:%s)(?:/|\\?|$)" '
                '"id:900450,phase:1,pass,nolog,ctl:ruleEngine=Off"\n'
            ) % alternatives

        methods_rule = ""
        method_override_rules = ""
        if allowed_methods:
            methods_str = " ".join(allowed_methods)
            # tx.allowed_methods dipakai rule bawaan CRS 911100 (method level HTTP asli).
            methods_rule = "SecAction \"id:900200,phase:1,pass,nolog,t:none,setvar:'tx.allowed_methods=" + methods_str + "'\"\n"
            # CRS bawaan (rule 920650) menandai SEMUA percobaan override method via param
            # _method / header X-HTTP-Method(-Override) sebagai serangan critical, termasuk
            # pola standar Laravel/Symfony (@method('PUT') dsb) - jadi false-positive kalau
            # app memang didesain begitu. Di sini rule itu diganti: override hanya diizinkan
            # kalau nilainya ada di daftar method yang diizinkan, selain itu tetap ditolak.
            method_override_rules = (
                "SecRuleRemoveById 920650\n"
                'SecRule ARGS:_method|REQUEST_HEADERS:X-HTTP-Method-Override|REQUEST_HEADERS:X-HTTP-Method|REQUEST_HEADERS:X-Method-Override "@pm ' + methods_str + '" "id:920650,phase:2,t:none,t:uppercase,pass,nolog"\n'
                'SecRule ARGS:_method|REQUEST_HEADERS:X-HTTP-Method-Override|REQUEST_HEADERS:X-HTTP-Method|REQUEST_HEADERS:X-Method-Override "!@pm ' + methods_str + '" "id:920651,phase:2,t:none,t:uppercase,deny,status:403,log,'
                'msg:\'Disallowed HTTP method override value\','
                'logdata:\'Requested method override: %{MATCHED_VAR}\','
                'severity:\'CRITICAL\','
                'tag:\'application-multi\',tag:\'language-multi\',tag:\'platform-multi\',tag:\'attack-protocol\'"\n'
            )

        directives = (
            whitelist_rule +
            bypass_rule +
            "Include @coraza.conf-recommended\n"
            "Include @crs-setup.conf.example\n"
            "SecAction \"id:900500,phase:1,pass,nolog,"
            "setvar:tx.blocking_paranoia_level=%s,"
            "setvar:tx.inbound_anomaly_score_threshold=%s,"
            "setvar:tx.outbound_anomaly_score_threshold=%s\"\n"
            "%s"
            "Include @owasp_crs/*.conf\n"
            "%s"
            "%s"
        ) % (paranoia, threshold, threshold, methods_rule, method_override_rules, engine_directive)

        if blacklist:
            directives += '\nSecRule REMOTE_ADDR "@ipMatch %s" "id:900600,phase:1,deny,status:403,log,msg:\'IP diblokir (blacklist)\'"' % ",".join(blacklist)
        if upload_filter_list:
            # Ekstensi dicek dari nama file asli (variabel FILES) - MIME dicek dari isi file asli
            # via Coraza @inspectFile (skrip generated menjalankan `file --mime-type`), BUKAN
            # dari header Content-Type yang dikirim client (gampang dipalsukan).
            # Mode whitelist: kedua jenis check (kalau ada) harus SAMA-SAMA lolos (AND) - lebih
            # ketat/aman. Mode blacklist: cukup SALAH SATU match utk memblokir (OR).
            exts = [e for e in upload_filter_list if '/' not in e]
            mimes = [e for e in upload_filter_list if '/' in e]
            if exts:
                ext_pattern = "|".join(re.escape(e) for e in exts)
                if upload_filter_mode == "whitelist":
                    directives += (
                        '\nSecRule FILES "!@rx \\.(?i:%s)$" '
                        '"id:900700,phase:2,t:none,deny,status:403,log,msg:\'Ekstensi file upload tidak diizinkan (whitelist)\'"'
                    ) % ext_pattern
                else:
                    directives += (
                        '\nSecRule FILES "@rx \\.(?i:%s)$" '
                        '"id:900700,phase:2,t:none,deny,status:403,log,msg:\'Ekstensi file upload diblokir (blacklist)\'"'
                    ) % ext_pattern
            if mimes and domain:
                script_path = self._write_upload_mime_script(domain, upload_filter_mode, mimes)
                directives += (
                    '\nSecRule FILES_TMPNAMES "@inspectFile %s" '
                    '"id:900701,phase:2,t:none,deny,status:403,log,msg:\'MIME type file upload tidak diizinkan (%s)\'"'
                ) % (script_path, upload_filter_mode)
        if custom_rules:
            directives += "\n# --- custom rules ---\n" + custom_rules.strip()
        return (
            "\tcoraza_waf {\n"
            "\t\tload_owasp_crs\n"
            "\t\tdirectives `\n"
            "\t\t\t" + directives.replace("\n", "\n\t\t\t") + "\n"
            "\t\t`\n"
            "\t}\n"
        )

    def _quote_caddy_arg(self, value):
        """Bungkus value jadi token Caddyfile yang aman (quoted, escape backslash+quote) -
        dipakai buat argumen directive yang isinya bisa mengandung spasi/karakter apa pun
        (mis. value env var worker mode), supaya tidak memecah directive-nya."""
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return '"%s"' % escaped

    def _backend_transport_block(self, s):
        """Blok `transport http` buat backend yang bicara HTTPS.

        Alamat backend disimpan tanpa skema (host:port), dan tanpa blok ini Caddy SELALU
        menyambung ke backend dengan HTTP polos. Backend yang mendengarkan dengan TLS tidak
        gagal dengan jelas saat disambung HTTP polos - ia menjawab 302 ke `https://<Host>/`,
        dan karena Location-nya dibangun dari header Host yang kita teruskan, browser
        dikirim balik ke domain ini lagi: ERR_TOO_MANY_REDIRECTS, tanpa satu pun galat di
        log Caddy maupun log backend. Kejadian nyata di panel.advance.web.id, 15 Agustus
        2026 - butuh probe langsung ke backend buat melihatnya, karena dari luar bentuknya
        cuma "situsnya loop".
        """
        if not s.get("backend_tls"):
            return ""
        lines = "\t\t\ttls\n"
        if s.get("backend_tls_insecure"):
            # Backend TLS lokal (mis. aaPanel di 127.0.0.1) memakai sertifikat self-signed.
            # Verifikasinya tidak menambah keamanan di jalur loopback yang tidak pernah
            # keluar dari mesin, tapi kalau tidak dimatikan hasilnya 502 - jadi opsinya
            # dibuat eksplisit, bukan diam-diam selalu menyala.
            lines += "\t\t\ttls_insecure_skip_verify\n"
        server_name = (s.get("backend_tls_server_name") or "").strip()
        if server_name:
            lines += "\t\t\ttls_server_name %s\n" % self._quote_caddy_arg(server_name)
        return "\t\ttransport http {\n%s\t\t}\n" % lines

    def _basic_auth_block(self, s):
        """Gerbang HTTP Basic Auth (popup username/password) untuk sebuah situs.

        Yang tersimpan HANYA hash argon2id - kata sandinya sendiri tidak pernah ditulis
        ke config.json maupun ke Caddyfile.

        Tanpa daftar jalur, seluruh situs digerbangi. Dengan jalur dipakai named matcher,
        karena slot matcher milik `basic_auth` hanya menampung SATU token.
        """
        if not s.get("basic_auth_enabled"):
            return ""

        users = [u for u in (s.get("basic_auth_users") or []) if u.get("username") and u.get("hash")]
        if not users:
            # Blok tanpa satu pun kredensial adalah gerbang yang tidak bisa dilewati siapa
            # pun. Lebih baik tidak memasang gerbangnya daripada mengunci situs orang
            # tanpa ada yang memegang kuncinya.
            return ""

        paths = [p for p in (s.get("basic_auth_paths") or []) if p]
        prefix = ""
        matcher = ""
        if paths:
            prefix = "\t@basic_auth_paths path %s\n" % " ".join(paths)
            matcher = "@basic_auth_paths "

        realm = (s.get("basic_auth_realm") or "").strip()
        realm_arg = (" %s" % self._quote_caddy_arg(realm)) if realm else ""

        credentials = "".join("\t\t%s %s\n" % (u["username"], u["hash"]) for u in users)
        return "%s\tbasic_auth %sargon2id%s {\n%s\t}\n" % (prefix, matcher, realm_arg, credentials)

    def _stopped_site_block(self, s):
        # A domain toggled off from the panel (StopSite) - this replaces its
        # ENTIRE block (no php_server/reverse_proxy/WAF/basic_auth at all),
        # so a stopped site can't still leak app behavior while "off". Every
        # other domain's block is untouched, and _apply_caddyfile reloads
        # rather than restarts the shared FrankenPHP process, so no other
        # site is interrupted by stopping this one.
        body = "\theader -Server\n"
        if self._is_ipv4_address(s.get("domain", "")):
            # Same reasoning as the normal block below: automatic HTTPS
            # can't issue a cert for a bare IP, so this still needs its own
            # internal cert or a plain-IP "site" would fail TLS entirely
            # even while stopped.
            body += "\ttls internal\n"
        body += "\trespond %s 503\n" % self._quote_caddy_arg(self._t("site_stopped_response"))
        body += "\tlog {\n\t\toutput file %s/logs/access-%s.log\n\t}\n" % (self.__install_dir, s["domain"])
        return "%s {\n%s}\n" % (s["domain"], body)

    def _site_block(self, s):
        if not s.get("enabled", True):
            return self._stopped_site_block(s)
        mode = s.get("mode", "php")
        body = "\theader -Server\n"
        if s.get("max_body_size"):
            # Generic per-site cap on request body size (Caddy's `request_body`
            # directive) - not tied to any one mode, so it applies regardless of
            # php/waf_php/waf_proxy. Not exposed in the UI yet; set directly in
            # config.json like `skip_waf` (see its comment in the waf_proxy branch).
            body += "\trequest_body {\n\t\tmax_size %s\n\t}\n" % s["max_body_size"]
        if s.get("tls_cert") and s.get("tls_key"):
            # Sertifikat statis per-site (mis. wildcard yang diterbitkan manual
            # di luar Caddy - DNS-01, CA lain, dsb). Menggantikan automatic
            # HTTPS Caddy SEPENUHNYA buat domain ini - tidak ada permintaan ke
            # Let's Encrypt maupun ke on_demand_tls sama sekali, jadi tidak ada
            # dependency ke endpoint `ask` manapun. Tidak diperpanjang otomatis
            # oleh Caddy - operator wajib ganti filenya sendiri sebelum expired.
            # Tidak diekspos di UI; diset langsung di config.json seperti
            # `skip_waf`/`max_body_size`.
            body += "\ttls %s %s\n" % (s["tls_cert"], s["tls_key"])
        elif self._is_ipv4_address(s.get("domain", "")):
            # Let's Encrypt (automatic HTTPS bawaan Caddy) tidak bisa menerbitkan sertifikat
            # buat alamat IP biasa - kalau dibiarkan tanpa directive tls, Caddy otomatis SKIP
            # HTTPS sama sekali buat host berupa IP (cuma jalan HTTP polos). `tls internal`
            # bikin Caddy pakai CA internal-nya sendiri buat generate sertifikat self-signed,
            # jadi HTTPS tetap bisa dipakai - browser bakal warning "not trusted" (wajar, self-
            # signed) kecuali root CA Caddy-nya diinstall manual ke device yang mengakses.
            body += "\ttls internal\n"
        elif s.get("on_demand_tls"):
            # Blok catch-all `https://` (lihat _on_demand_block): sertifikat host yang belum
            # dikenal diminta ke Let's Encrypt SAAT koneksi pertama, tapi hanya kalau endpoint
            # `ask` di blok global menjawab 200 - tanpa itu siapa pun bisa menghabiskan kuota
            # penerbitan dengan mengarahkan domain acak ke IP server ini.
            body += "\ttls {\n\t\ton_demand\n\t}\n"
        if s.get("force_https"):
            # Redirect otomatis HTTP->HTTPS sudah ditangani Caddy (automatic HTTPS) selama
            # domain berhasil dapat sertifikat Let's Encrypt - toggle ini menambahkan HSTS
            # supaya browser SELALU pakai HTTPS ke depannya (termasuk kunjungan pertama via
            # link http://), dan tidak bisa di-downgrade lewat MITM.
            body += "\theader Strict-Transport-Security \"max-age=31536000; includeSubDomains\"\n"
        body += self._basic_auth_block(s)
        if mode in ("waf_php", "waf_proxy"):
            # PENTING - ditemukan via testing curl langsung: kalau coraza_waf men-deny request,
            # coraza-caddy tidak menulis response secara normal - ia me-return caddyhttp.HandlerError
            # yang dirender oleh error handler BAWAAN Caddy, jalur ini TIDAK melewati writer yang
            # dipakai directive "header" di atas, jadi "Server: FrankenPHP Caddy" tetap bocor di
            # response 403 meski berhasil dihapus di response normal. handle_errors di bawah
            # memaksa error page dirender lewat handler kita sendiri supaya "header -Server" ikut
            # berlaku juga di response yang diblokir WAF.
            body += (
                "\thandle_errors {\n"
                "\t\theader -Server\n"
                "\t\trespond \"{http.error.status_code} {http.error.status_text} [ref:{http.error.id}]\" {http.error.status_code}\n"
                "\t}\n"
            )
        if mode in ("waf_php", "waf_proxy") and not s.get("skip_waf"):
            # skip_waf: the coraza_waf Caddy module wraps the ResponseWriter for
            # EVERY request on this site regardless of whether any rule fires -
            # ctl:ruleEngine=Off (see waf_bypass_paths) only turns off rule
            # EVALUATION, not that wrapping. Found proxying Reverb (realtime ATS
            # chat) through this same waf_proxy mode: a WebSocket upgrade's
            # "101 Switching Protocols" response headers never reached the
            # client at all - curl and Node's `ws` both saw the connection jump
            # straight to raw frame bytes with no HTTP status line, because
            # coraza-caddy's wrapper buffers/consumes the response instead of
            # passing an upgrade through untouched. Turning off rule evaluation
            # for the path changed nothing, because the wrapper itself was still
            # in the pipeline; only skipping the module's registration entirely
            # fixed it. Only meaningful for sites with no WAF need at all (a
            # WebSocket-only proxy target). Not exposed in the UI, only settable
            # the way this flag itself was added - editing config.json directly
            # and calling _apply_caddyfile.
            body += self._waf_block(
                s.get("waf_engine", "on"), s.get("waf_paranoia", 1), s.get("waf_threshold", 5),
                s.get("waf_custom_rules", ""), s.get("waf_whitelist", []), s.get("waf_blacklist", []),
                s.get("waf_allowed_methods", []),
                s.get("waf_upload_filter_mode", "blacklist"),
                s.get("waf_upload_filter_list", []) if s.get("waf_upload_filter_enabled") else [],
                s.get("log_name") or s.get("domain"),
                s.get("waf_bypass_paths", [])
            )
        if mode == "waf_proxy":
            backends = s.get("backends", [])
            policy = s.get("lb_policy") or "round_robin"
            health_uri = s.get("health_uri", "")
            health_interval = s.get("health_interval", 30)
            rp_body = "\t\tlb_policy %s\n" % policy
            if health_uri:
                rp_body += (
                    "\t\thealth_uri %s\n"
                    "\t\thealth_interval %ss\n"
                    "\t\thealth_timeout 5s\n"
                ) % (health_uri, health_interval)
            rp_body += self._backend_transport_block(s)
            root_redirect = (s.get("root_redirect") or "").strip()
            if root_redirect.startswith("/") and not any(ch in root_redirect for ch in " \t\r\n{}"):
                # Pengalihan "/" -> path aplikasi dilakukan Caddy, BUKAN aksi `redirect` Coraza:
                # Coraza menganggapnya interupsi WAF sehingga pengunjung malah melihat halaman
                # galat "[ref:...]" alih-alih dialihkan. Berjalan setelah coraza_waf (order first).
                body += "\t@root_redirect path /\n\tredir @root_redirect %s 302\n" % root_redirect
            body += "\treverse_proxy %s {\n%s\t}\n" % (" ".join(backends), rp_body)
        elif s.get("worker_enabled") and s.get("worker_type") == "standalone" and s.get("worker_port"):
            # Worker standalone: proses `frankenphp php-server --worker=...` TERPISAH dikelola
            # systemd unit sendiri (lihat _apply_worker_unit), listen di 127.0.0.1:<port> lokal
            # saja - domain publik cuma reverse_proxy ke situ. Beda dari embedded: restart/deploy
            # domain ini TIDAK ikut me-restart proses FrankenPHP utama yang dipakai domain lain.
            body += "\treverse_proxy 127.0.0.1:%s\n" % s["worker_port"]
        else:
            if s.get("worker_enabled") and s.get("worker_script"):
                # Worker embedded: worker jalan DI DALAM proses FrankenPHP utama yang dipakai
                # bareng domain lain - aplikasi tetap "hidup" di memory antar-request (tidak boot
                # ulang tiap request kayak mode classic), butuh worker script yang implementasi
                # protokol worker FrankenPHP sendiri (mis. Laravel Octane nyediain
                # vendor/laravel/octane/bin/frankenphp-worker.php siap pakai).
                #
                # env vars (mis. APP_BASE_PATH buat Laravel Octane) WAJIB di-set eksplisit di
                # sini - worker script Octane butuh APP_BASE_PATH dari env, yang normalnya
                # otomatis di-set oleh `php artisan octane:frankenphp`, tapi TIDAK PERNAH ke-set
                # kalau worker dipanggil langsung lewat directive `worker` Caddyfile murni
                # (kejadian nyata: web mati total - "Cannot find application base path" - baru
                # ketahuan setelah worker mode diaktifkan tanpa env ini).
                env_lines = "".join(
                    "\t\t\tenv %s %s\n" % (k, self._quote_caddy_arg(v))
                    for k, v in (s.get("worker_env") or {}).items()
                )
                php_server_block = (
                    "\tphp_server {\n"
                    "\t\tworker {\n"
                    "\t\t\tfile %s\n"
                    "\t\t\tnum %s\n"
                    "%s"
                    "\t\t}\n"
                    "\t}\n"
                ) % (s["worker_script"], s.get("worker_num", 4), env_lines)
            else:
                php_server_block = "\tphp_server\n"
            body += "\troot * %s\n\tencode gzip\n%s" % (s["root"], php_server_block)
        body += "\tlog {\n\t\toutput file %s/logs/access-%s.log\n\t}\n" % (self.__install_dir, s.get("log_name") or s["domain"])
        return "%s {\n%s}\n" % (s["domain"], body)

    def _on_demand_settings(self, sites):
        """Pengaturan on-demand TLS yang valid, atau None. Valid = aktif, URL `ask` https,
        dan situs templatenya masih terdaftar & berjalan (blok catch-all disalin darinya)."""
        od = self._get_config().get("on_demand_tls") or {}
        if not od.get("enabled"):
            return None
        ask = (od.get("ask") or "").strip()
        template = (od.get("template") or "").strip()
        if not ask.startswith("https://") or not template:
            return None
        if not any(s.get("domain") == template and s.get("enabled", True) for s in sites):
            return None
        return {"ask": ask, "template": template}

    def _on_demand_block(self, sites, od):
        """Blok `https://` (catch-all) = salinan situs template + `tls { on_demand }`.
        Salinannya satu blok sendiri, bukan alamat tambahan di blok template, supaya sertifikat
        domain template sendiri tetap diterbitkan biasa dan tidak ikut diminta ke endpoint
        `ask` (yang justru menolak host pusat)."""
        template = next(s for s in sites if s.get("domain") == od["template"])
        block = dict(template)
        block["domain"] = "https://"
        block["log_name"] = "on-demand"
        block["on_demand_tls"] = True
        return self._site_block(block)

    def _build_caddyfile_content(self, sites, port, root):
        # Admin endpoint dipakai HANYA untuk reload tanpa putus (lihat _apply_config).
        # Sengaja unix socket, bukan TCP localhost:2019: soket ikut izin berkas, sedangkan
        # port TCP bisa diketuk proses mana pun di mesin ini. Catatan jujur soal batasnya -
        # frankenphp jalan sebagai www dan kode PHP situs juga jalan di dalamnya sebagai www,
        # jadi situs yang jebol tetap bisa menjangkau soket ini. Itu bukan pintu baru: berkas
        # Caddyfile pun sudah chown www:www, jadi situs yang jebol sudah bisa menulis ulang
        # konfigurasi - bedanya cuma "berlaku sekarang" vs "berlaku saat restart berikutnya".
        # Memisahkan betul-betul butuh PHP jalan sebagai user lain dari frankenphp.
        global_opts = (
            "\tfrankenphp\n\torder php_server before file_server\n"
            "\tadmin unix/%s\n"
        ) % self.__admin_socket
        needs_waf = any(s.get("mode") in ("waf_php", "waf_proxy") for s in sites)
        if needs_waf:
            global_opts += "\torder coraza_waf first\n"
        # force_http1: WebSocket upgrade (Connection/Upgrade headers) is an
        # HTTP/1.1-only mechanism - it has no meaning in HTTP/2, which needs the
        # very different RFC 8441 Extended CONNECT instead. Caddy advertises h2/h3
        # by default, browsers negotiate it automatically for a fresh connection,
        # and a WebSocket client sending classic upgrade headers over that h2
        # connection gets a bare 500 from the proxied backend. `protocols` can only
        # be pinned per LISTENER (a `servers` global-options block), not inside a
        # site block, because ALPN is negotiated before Caddy even knows which
        # site (Host/SNI) the connection is for - irrelevant on shared :443, but
        # this flag only makes sense for a site on its OWN port anyway (e.g. a
        # WebSocket backend like Reverb proxied on domain:PORT). Discovered wiring
        # Reverb (realtime ATS chat) behind this same reverse_proxy machinery:
        # curl forced to --http1.1 worked every time, curl's default
        # (h2-preferring) failed identically to a real browser. Not exposed in the
        # UI, only settable the way it was added - editing config.json directly
        # and calling _apply_caddyfile.
        for site in sites:
            if not site.get("force_http1"):
                continue
            domain = site.get("domain", "")
            if ":" not in domain:
                continue
            listen_port = domain.rsplit(":", 1)[1]
            if not listen_port.isdigit():
                continue
            global_opts += "\tservers :%s {\n\t\tprotocols h1\n\t}\n" % listen_port
        if sites:
            email = next((s.get("email") for s in sites if s.get("email")), "")
            if email:
                global_opts += "\temail %s\n" % email
            od = self._on_demand_settings(sites)
            if od:
                global_opts += "\ton_demand_tls {\n\t\task %s\n\t}\n" % od["ask"]
            blocks = [self._site_block(s) for s in sites]
            if od:
                blocks.append(self._on_demand_block(sites, od))
            return "{\n%s}\n\n%s" % (global_opts, "\n".join(blocks))
        else:
            site_block = (
                "\troot * %s\n"
                "\tencode gzip\n"
                "\theader -Server\n"
                "\tphp_server\n"
                "\tlog {\n"
                "\t\toutput file %s/logs/access.log\n"
                "\t}\n"
            ) % (root, self.__install_dir)
            return "{\n%s}\n\n:%s {\n%s}\n" % (global_opts, port, site_block)

    def _validate_caddyfile_content(self, content):
        tmp = "/tmp/frankenphp_validate_%d.conf" % int(time.time() * 1000)
        public.WriteFile(tmp, content)
        shell = public.ExecShell("%s validate --config %s --adapter caddyfile 2>&1" % (self.__bin, tmp))
        out = shell[0] if shell and shell[0] else ""
        public.ExecShell("rm -f %s" % tmp)
        valid = "Valid configuration" in out
        return valid, out

    def _apply_caddyfile(self, sites, port, root):
        """Bangun+validasi Caddyfile dulu, baru diterapkan+restart. Return (True,None) atau (False, pesan_error)."""
        content = self._build_caddyfile_content(sites, port, root)
        valid, out = self._validate_caddyfile_content(content)
        if not valid:
            err_lines = [l for l in out.splitlines() if 'error' in l.lower()]
            err_msg = err_lines[-1] if err_lines else (out.strip().splitlines()[-1] if out.strip() else "unknown error")
            return False, self._t("config_invalid_not_applied", detail=err_msg)

        if getattr(self, "_dry_run", False):
            try:
                with open(self.__caddyfile, "r", encoding="utf-8") as f:
                    current = f.read()
            except Exception:
                current = ""
            self._dry_run_diff = "\n".join(difflib.unified_diff(
                current.splitlines(), content.splitlines(), "Caddyfile (current)", "Caddyfile (after)", lineterm="", n=1))
            return False, "DRY-RUN"

        # Penjaga edit manual: plugin ini menulis ulang SELURUH Caddyfile, jadi blok yang
        # ditambahkan dengan tangan (atau oleh skrip/AI) hilang tanpa pesan pada simpan
        # berikutnya - termasuk simpan otomatis timer CC Defense. Sudah terjadi: satu situs
        # hilang dan sertifikatnya ikut mati (6 Des 2026). Sekarang tolak, simpan salinan,
        # dan sebut bloknya; operator memutuskan lewat ResolveDrift / CLI.
        if not getattr(self, "_drift_override", False):
            drift = self._caddyfile_drift()
            if drift:
                if not os.path.exists(drift["backup"]):
                    try:
                        with open(drift["backup"], "w", encoding="utf-8") as f:
                            f.write(drift["_disk"])
                    except Exception:
                        pass
                return False, self._t(
                    "caddyfile_drift",
                    extra=", ".join(drift["unmanaged"]) or "-",
                    missing=", ".join(drift["missing"]) or "-",
                    backup=drift["backup"],
                )

        self._atomic_write(self.__caddyfile, content)
        public.ExecShell("mkdir -p %s" % os.path.dirname(self.__caddyfile_hash_file))
        public.WriteFile(self.__caddyfile_hash_file, self._sha256(content) + "\n")
        # Direktori soket admin harus ada sebelum frankenphp mencoba membuatnya.
        public.ExecShell("mkdir -p %s" % os.path.dirname(self.__admin_socket))
        public.ExecShell("chown -R www:www %s" % self.__install_dir)

        # Reload dulu, restart hanya kalau reload gagal. Ini bukan sekadar
        # penghematan waktu: panel ini sendiri bisa dilayani FrankenPHP
        # (domain panel bermode waf_proxy), jadi "systemctl restart" memutus
        # koneksi yang sedang membawa jawaban simpan itu sendiri - spinner
        # "Saving & restarting..." menggantung selamanya dan refresh pertama
        # kena ERR_CONNECTION_REFUSED karena port memang belum terikat lagi.
        # Reload menukar konfigurasi tanpa melepas listener, jadi koneksi yang
        # sedang jalan tidak ikut mati. Konfigurasinya sudah divalidasi di atas.
        reload_cmd = "%s reload --config %s --adapter caddyfile --address unix/%s 2>&1" % (
            self.__bin, self.__caddyfile, self.__admin_socket
        )
        out = public.ExecShell(reload_cmd)
        reloaded = self._service_running() and not self._reload_failed(out)
        if not reloaded:
            # Instance lama mungkin belum punya admin socket (mis. baru upgrade
            # dari versi yang menulis "admin off"), jadi sekali restart tetap
            # diperlukan supaya konfigurasi baru - termasuk socket itu - terpasang.
            public.ExecShell("systemctl restart %s" % self.__service)
            time.sleep(2)
        return True, None

    @staticmethod
    def _reload_failed(shell_out):
        text = (shell_out[0] if isinstance(shell_out, (list, tuple)) else shell_out) or ""
        if isinstance(text, bytes):
            text = text.decode("utf-8", "ignore")
        low = text.lower()
        return ("error" in low) or ("refused" in low) or ("no such file" in low)

    # ---- install/uninstall (custom async flow, dipoll dari index.html) ----

    def _remember_admin_ip(self):
        """Catat IP yang baru saja membuka halaman plugin ini.

        Untuk sampai ke sini seseorang harus sudah lolos login aaPanel, jadi IP-nya adalah
        IP operator - dan auto-block tidak boleh pernah memblokirnya. Tanpa pagar ini,
        satu salah tangkap WAF pada formulir panel sendiri cukup untuk mengunci pemilik
        server dari panelnya: rule blacklist berjalan di phase 1 dan menolak SEMUA jalur,
        bukan hanya yang memicu, sehingga satu-satunya jalan pulih adalah lewat SSH.
        Sudah terjadi (15 Agustus 2026).
        """
        try:
            ip = public.GetClientIp()
        except Exception:
            return
        if not ip:
            return
        seen = self._admin_ips_raw()
        seen[ip] = int(time.time())
        cutoff = time.time() - self.__admin_ip_ttl_days * 86400
        seen = {k: v for k, v in seen.items() if v >= cutoff}
        try:
            os.makedirs(os.path.dirname(self.__admin_ips_file), exist_ok=True)
            public.WriteFile(self.__admin_ips_file, json.dumps(seen))
        except Exception:
            pass

    def _admin_ips_raw(self):
        if not os.path.exists(self.__admin_ips_file):
            return {}
        try:
            data = json.loads(public.ReadFile(self.__admin_ips_file) or "{}")
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _admin_ips(self):
        """IP operator yang masih dalam masa berlaku - kebal auto-block."""
        cutoff = time.time() - self.__admin_ip_ttl_days * 86400
        return {ip for ip, ts in self._admin_ips_raw().items() if ts >= cutoff}

    def _service_running(self):
        shell = public.ExecShell("systemctl is-active %s" % self.__service)
        return bool(shell and shell[0] and shell[0].strip() == "active")

    def CheckInstalled(self, get):
        # Dipanggil setiap kali halaman plugin dibuka - satu-satunya titik yang pasti
        # dilewati operator, jadi di sinilah IP-nya dicatat.
        self._remember_admin_ip()
        installed = self._is_installed()
        data = {"installed": installed, "running": False}
        if installed:
            # `running` WAJIB ikut di sini. Ini endpoint yang dipanggil fpInit() saat
            # halaman dibuka, dan header merender pill statusnya dari fpState.running -
            # kunci yang hilang dibaca JavaScript sebagai undefined, alias "Stopped".
            # Akibatnya panel selalu bilang layanannya mati begitu halaman di-refresh,
            # betapapun sehatnya service-nya, dan baru berubah setelah seseorang menekan
            # Start/Stop/Restart (yang balasannya lewat GetServerStatus). Bohong yang
            # meyakinkan: orang akan menekan Start pada layanan yang sedang melayani.
            data["version"] = self._get_version()
            data.update(self._config_for_ui())
            data["running"] = self._service_running()
            data["caddyfile_drift"] = self._drift_for_ui()
        return data

    # Kurasi manual dari rilis resmi php/frankenphp - tiap rilis FrankenPHP membundel SATU
    # versi PHP tetap (tidak ada pilihan versi PHP per-rilis dari upstream), jadi "pilih versi
    # PHP" di sini sebenarnya diterjemahkan ke "pilih tag rilis FrankenPHP tertentu yang
    # terbukti (dicek manual via `frankenphp version`) membundel versi itu". Perlu di-refresh
    # manual kalau upstream merilis versi PHP baru lagi - lihat php/frankenphp/releases.
    # PHP 8.2 TIDAK tersedia lewat rilis resmi mana pun (lompat dari 8.3 ke 8.4) - kalau perlu
    # 8.2, satu-satunya jalan adalah build custom via static-php-cli, di luar fitur ini.
    __php_version_tags = {
        "latest": "",       # selalu ambil /releases/latest (PHP terbaru yg dibundel, saat ini 8.5.x)
        "8.4": "v1.10.1",   # PHP 8.4.16
        "8.3": "v1.2.5",    # PHP 8.3.13
    }
    __release_tag_re = re.compile(r'^v\d+\.\d+\.\d+$')
    __custom_php_version_re = re.compile(r'^\d+\.\d+(\.\d+)?$')

    # Daftar extension yang didukung static-php-cli 2.8.5 (config/ext.json di repo tsb, dicek
    # manual) - whitelist TERTUTUP karena nilai ini masuk mentah ke perintah shell `spc build`,
    # jadi harus divalidasi ketat (bukan sekadar filter karakter) supaya tidak bisa disusupi.
    __spc_extensions = (
        "amqp", "apcu", "ast", "bcmath", "brotli", "bz2", "calendar", "com_dotnet", "ctype",
        "curl", "dba", "decimal", "deepclone", "dio", "dom", "ds", "enchant", "ev", "event",
        "excimer", "exif", "ffi", "fileinfo", "filter", "ftp", "gd", "gettext", "glfw", "gmp",
        "gmssl", "grpc", "iconv", "igbinary", "imagick", "imap", "inotify", "intl", "ldap",
        "libxml", "lz4", "maxminddb", "mbregex", "mbstring", "mcrypt", "memcache", "memcached",
        "mongodb", "msgpack", "mysqli", "mysqlnd", "mysqlnd_ed25519", "mysqlnd_parsec", "oci8",
        "odbc", "opcache", "openssl", "opentelemetry", "parallel", "password-argon2", "pcntl",
        "pcov", "pdo", "pdo_mysql", "pdo_odbc", "pdo_pgsql", "pdo_sqlite", "pdo_sqlsrv", "pgsql",
        "phar", "posix", "protobuf", "rar", "rdkafka", "readline", "redis", "session", "shmop",
        "simdjson", "simplexml", "snappy", "snmp", "soap", "sockets", "sodium", "spx", "sqlite3",
        "sqlsrv", "ssh2", "swoole", "swoole-hook-mysql", "swoole-hook-odbc", "swoole-hook-pgsql",
        "swoole-hook-sqlite", "swow", "sysvmsg", "sysvsem", "sysvshm", "tidy", "tokenizer",
        "trader", "uuid", "uv", "xdebug", "xhprof", "xlswriter", "xml", "xmlreader", "xmlwriter",
        "xsl", "xz", "yac", "yaml", "zip", "zlib", "zstd",
    )
    # Preset yang cukup buat kebanyakan app Laravel/umum - dicentang default di UI, sisanya
    # (114 - 35 = 79 extension lain) tetap bisa dicentang manual kalau perlu.
    #
    # mbregex WAJIB ikut, jangan dihapus walau terlihat seperti duplikat mbstring.
    # Keduanya extension terpisah di static-php-cli: mbstring saja TIDAK membawa
    # oniguruma, sehingga mb_split()/mb_ereg()/mb_ereg_replace() tidak ada. Laravel
    # memakai mb_split() di Illuminate\Support\Str::studly() - fungsi yang dipanggil
    # saat boot, jadi tanpa mbregex SETIAP perintah artisan dan setiap request mati
    # dengan "Call to undefined function Illuminate\Support\mb_split()".
    # Ketahuan saat deploy Laravel 12 ke build hasil preset lama (13 Agustus 2026).
    __spc_extensions_recommended = (
        "bcmath", "ctype", "curl", "dom", "fileinfo", "filter", "gd", "gmp", "iconv", "intl",
        "mbregex", "mbstring", "mysqli", "mysqlnd", "opcache", "openssl", "pcntl", "pdo", "pdo_mysql",
        "pdo_pgsql", "pdo_sqlite", "pgsql", "phar", "posix", "redis", "session", "simplexml",
        "sockets", "sodium", "sqlite3", "tokenizer", "xml", "xmlreader", "xmlwriter", "zip",
        "zlib",
    )

    __spc_default_version = "2.8.5"
    __spc_version_re = re.compile(r'^\d+\.\d+\.\d+$')
    __spc_config_file = __install_dir + "/data/spc-extensions.json"
    # Sengaja di dalam __plugin_dir (BUKAN __install_dir) - token ini preferensi user, bukan
    # bagian dari state instalasi FrankenPHP, jadi harus tetap ada meski di-uninstall/install
    # ulang (__install_dir kena rm -rf total tiap uninstall). Ketemu langsung: token hilang
    # gara-gara ini pas testing uninstall+reinstall, bikin build custom berikutnya kena rate
    # limit GitHub API (403 berulang -> build gagal) karena tidak ada token lagi.
    __github_token_file = __plugin_dir + "/data/.github_token"

    def GetGithubTokenStatus(self, get):
        return {"status": True, "set": os.path.exists(self.__github_token_file)}

    def SetGithubToken(self, get):
        """Token GitHub (Personal Access Token, tidak perlu scope apa pun) - dipakai
        static-php-cli saat build custom supaya panggilan ke api.github.com pakai kuota
        akun (5000/jam) bukan kuota anonim per-IP (cuma 60/jam) - build custom bisa manggil
        api.github.com puluhan kali (cek rilis tiap source), gampang kena 403 rate-limit
        tanpa token ini, apalagi kalau IP server dipakai bareng (cloud/NAT). Write-only:
        token tidak pernah dikirim balik ke frontend setelah disimpan."""
        token = get.token.strip() if ('token' in get and get.token.strip()) else ""
        if len(token) < 10:
            return public.ReturnMsg(False, self._t("gh_token_too_short"))
        os.makedirs(os.path.dirname(self.__github_token_file), exist_ok=True)
        public.WriteFile(self.__github_token_file, token)
        os.chmod(self.__github_token_file, 0o600)
        return public.ReturnMsg(True, self._t("gh_token_saved"))

    def RemoveGithubToken(self, get):
        if os.path.exists(self.__github_token_file):
            os.remove(self.__github_token_file)
        return public.ReturnMsg(True, self._t("gh_token_removed"))

    def _get_spc_config(self):
        """Config extension static-php-cli (versi + daftar extension) - disimpan di file,
        BUKAN hardcode Python, supaya bisa di-refresh dari UI tanpa update kode plugin.
        File belum ada (instalasi baru) -> bootstrap dari default yang sudah teruji manual."""
        if os.path.exists(self.__spc_config_file):
            try:
                cfg = json.loads(public.ReadFile(self.__spc_config_file))
                if cfg.get("extensions") and cfg.get("spc_version"):
                    return cfg
            except:
                pass
        default = {
            "spc_version": self.__spc_default_version,
            "extensions": list(self.__spc_extensions),
            "recommended": list(self.__spc_extensions_recommended),
        }
        os.makedirs(os.path.dirname(self.__spc_config_file), exist_ok=True)
        public.WriteFile(self.__spc_config_file, json.dumps(default))
        return default

    def GetPhpVersionOptions(self, get):
        return {"status": True, "options": list(self.__php_version_tags.keys())}

    def GetSpcExtensionOptions(self, get):
        cfg = self._get_spc_config()
        return {
            "status": True,
            "spc_version": cfg["spc_version"],
            "extensions": cfg["extensions"],
            "recommended": cfg["recommended"],
        }

    def RefreshSpcExtensions(self, get):
        """Ambil ulang daftar extension yang didukung dari config/ext.json static-php-cli
        pada VERSI yang diminta (admin isi manual) - supaya bisa dapat extension yang baru
        dirilis tanpa nunggu update kode plugin. Versi ini JUGA yang akan dipakai proses
        build custom berikutnya (Install_frankenphp), jadi pastikan versi yang dipilih
        memang kompatibel dengan alur build.sh (belum tentu semua versi baru langsung aman)."""
        version = get.spc_version.strip() if ('spc_version' in get and get.spc_version.strip()) else ""
        if not self.__spc_version_re.match(version):
            return public.ReturnMsg(False, self._t("spc_version_invalid"))

        url = "https://raw.githubusercontent.com/crazywhalecc/static-php-cli/%s/config/ext.json" % version
        shell = public.ExecShell("curl -sL --fail --max-time 30 '%s'" % url)
        raw = shell[0] if shell and shell[0] else ""
        try:
            data = json.loads(raw)
            new_extensions = sorted(data.keys())
        except:
            return public.ReturnMsg(False, "Gagal mengambil/parse config/ext.json untuk versi " + version + " - cek apakah tag rilis tsb benar-benar ada di static-php-cli")
        if len(new_extensions) < 20:
            return public.ReturnMsg(False, self._t("spc_refresh_too_few", count=len(new_extensions)))

        old_cfg = self._get_spc_config()
        old_extensions = set(old_cfg["extensions"])
        added = sorted(set(new_extensions) - old_extensions)
        removed = sorted(old_extensions - set(new_extensions))
        # rekomendasi lama dipertahankan sepanjang masih ada di daftar baru - jangan sampai
        # UI nyimpen extension yang sudah tidak dikenal lagi.
        new_recommended = sorted(set(old_cfg["recommended"]) & set(new_extensions))

        new_cfg = {"spc_version": version, "extensions": new_extensions, "recommended": new_recommended}
        os.makedirs(os.path.dirname(self.__spc_config_file), exist_ok=True)
        public.WriteFile(self.__spc_config_file, json.dumps(new_cfg))

        msg = self._t("spc_refresh_success", version=version, count=len(new_extensions))
        if added:
            msg += self._t("spc_refresh_added", list=", ".join(added[:20]) + (self._t("more_suffix") if len(added) > 20 else ""))
        if removed:
            msg += self._t("spc_refresh_removed", list=", ".join(removed[:20]) + (self._t("more_suffix") if len(removed) > 20 else ""))
        result = public.ReturnMsg(True, msg)
        result["extensions"] = new_extensions
        result["recommended"] = new_recommended
        result["added"] = added
        result["removed"] = removed
        return result

    def _add_soft_install_task(self, name, shell_cmd):
        """Daftarkan shell command ke tabel `tasks` aaPanel - INI (bukan panelTask.bt_task/
        task_list) yang jadi sumber badge/message-box "Task" install plugin/software bawaan
        aaPanel, dipoll tiap 2 detik oleh BTTask.task.soft_task(). Sempat salah pakai
        panelTask.bt_task sebelumnya - itu jalan (task_list-nya sendiri valid & tereksekusi
        via daemon BT-Task yang sama), tapi TIDAK muncul di message box karena UI message-box
        aaPanel baca dari tabel `tasks`, bukan `task_list`. Wajib juga tulis tip file
        /tmp/panelTask.pl - poller-nya SKIP total kalau file ini tidak ada, task bisa nyangkut
        di status 'waiting' selamanya kalau lupa."""
        public.M('tasks').add(
            'id,name,type,status,addtime,execstr',
            (None, name, 'execshell', '0', time.strftime('%Y-%m-%d %H:%M:%S'), shell_cmd)
        )
        public.WriteFile('/tmp/panelTask.pl', 'True')

    def Install(self, get):
        if self._is_installed():
            return public.ReturnMsg(False, self._t("already_installed"))

        php_version = get.php_version.strip() if ('php_version' in get and get.php_version.strip()) else "latest"

        if php_version == "custom":
            custom_version = get.custom_php_version.strip() if ('custom_php_version' in get and get.custom_php_version.strip()) else ""
            if not self.__custom_php_version_re.match(custom_version):
                return public.ReturnMsg(False, self._t("php_version_invalid"))

            spc_cfg = self._get_spc_config()
            spc_version = spc_cfg["spc_version"]

            ext_raw = get.extensions if 'extensions' in get else ""
            extensions = sorted(set(e.strip() for e in ext_raw.split(",") if e.strip()))
            if not extensions:
                return public.ReturnMsg(False, self._t("pick_min_1_ext"))
            unknown = [e for e in extensions if e not in spc_cfg["extensions"]]
            if unknown:
                return public.ReturnMsg(False, self._t("unknown_extensions", list=", ".join(unknown)))

            # static-php-cli tolak build kalau swoole-hook-X dan pdo_X (yg disediakan hook itu)
            # sama-sama aktif - dicek langsung di source spc (src/SPC/builder/extension/
            # swoole_hook_{pgsql,sqlite,odbc}.php: method validate()). swoole-hook-mysql TIDAK
            # kena aturan ini (tidak override validate()), jadi tidak dicek di sini.
            ext_set = set(extensions)
            for hook, pdo_ext in (
                ("swoole-hook-pgsql", "pdo_pgsql"),
                ("swoole-hook-sqlite", "pdo_sqlite"),
                ("swoole-hook-odbc", "pdo_odbc"),
            ):
                if hook in ext_set and pdo_ext in ext_set:
                    return public.ReturnMsg(False, self._t("conflicting_extensions", hook=hook, pdo=pdo_ext))

            public.ExecShell("echo '' > %s" % self.__install_log)
            shell_cmd = "bash %s/install.sh install custom %s %s %s" % (
                self.__plugin_dir, custom_version, ",".join(extensions), spc_version
            )
            # Daftar ke antrian install/software bawaan aaPanel (tabel `tasks`, BUKAN
            # panelTask.bt_task/task_list) - dieksekusi oleh daemon BT-Task yang berjalan
            # terpisah dari proses request HTTP ini, jadi proses build (bisa 15-40+ menit)
            # benar-benar lepas dari koneksi browser/panel. Progress juga otomatis muncul
            # di badge/message-box Task aaPanel sendiri, di luar polling GetInstallLog
            # milik plugin ini.
            self._add_soft_install_task("Install FrankenPHP (build custom PHP %s)" % custom_version, shell_cmd)
            return public.ReturnMsg(True, self._t("custom_build_started", spc_version=spc_version))

        if php_version not in self.__php_version_tags:
            return public.ReturnMsg(False, self._t("unknown_php_version_choice", version=php_version))
        release_tag = self.__php_version_tags[php_version]
        if release_tag and not self.__release_tag_re.match(release_tag):
            return public.ReturnMsg(False, self._t("internal_release_tag_invalid"))  # pengaman, seharusnya tidak pernah kena

        public.ExecShell("echo '' > %s" % self.__install_log)
        shell_cmd = "bash %s/install.sh install %s" % (self.__plugin_dir, release_tag)
        self._add_soft_install_task("Install FrankenPHP", shell_cmd)
        return public.ReturnMsg(True, self._t("install_started"))

    def GetInstalledExtensions(self, get):
        """Extension yang benar-benar ada di binary terpasang.

        Dipakai UI Rebuild untuk mencentang kondisi saat ini, supaya rebuild
        bersifat menambah/mengurangi dari yang berjalan - bukan mulai dari
        preset kosong yang diam-diam menghilangkan extension.

        Nama modul PHP != nama extension static-php-cli untuk sebagian kasus,
        jadi hasilnya dipetakan balik dan disaring ke daftar yang dikenal spc.
        """
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))

        shell = public.ExecShell(
            "%s php-cli -r 'echo implode(\",\", get_loaded_extensions());' 2>/dev/null" % self.__bin
        )
        raw = (shell[0] if shell and shell[0] else "").strip()
        loaded = set(e.strip() for e in raw.split(",") if e.strip())
        if not loaded:
            return public.ReturnMsg(False, self._t("read_installed_ext_failed"))

        spc_cfg = self._get_spc_config()
        known = set(spc_cfg["extensions"])

        # padanan yang namanya berbeda antara modul PHP dan extension spc
        aliases = {"Zend OPcache": "opcache"}
        detected = set()
        for mod in loaded:
            name = aliases.get(mod, mod.lower())
            if name in known:
                detected.add(name)

        # mbregex tidak muncul sebagai modul tersendiri - ia bagian mbstring yang
        # hanya ada kalau dibangun dengan oniguruma, jadi dideteksi lewat fungsinya.
        probe = public.ExecShell(
            "%s php-cli -r 'exit(function_exists(\"mb_split\") ? 0 : 1);' >/dev/null 2>&1; echo $?" % self.__bin
        )
        if (probe[0] if probe and probe[0] else "1").strip() == "0" and "mbregex" in known:
            detected.add("mbregex")

        return public.ReturnMsg(True, ",".join(sorted(detected)))

    def Rebuild(self, get):
        """Build ulang binary dengan daftar extension baru, instalasi tetap utuh.

        Install() sengaja menolak jalan kalau binary sudah ada, dan satu-satunya
        jalur lain (Uninstall lalu Install) ikut menghapus Caddyfile beserta
        seluruh konfigurasi situs. Rebuild mengisi celah itu: hanya binary yang
        ditukar, dan hanya setelah binary baru terbukti jalan serta memuat semua
        extension yang diminta (lihat verifikasi di install.sh).
        """
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))

        custom_version = get.custom_php_version.strip() if ('custom_php_version' in get and get.custom_php_version.strip()) else ""
        if not self.__custom_php_version_re.match(custom_version):
            return public.ReturnMsg(False, self._t("php_version_invalid"))

        spc_cfg = self._get_spc_config()
        spc_version = spc_cfg["spc_version"]

        ext_raw = get.extensions if 'extensions' in get else ""
        extensions = sorted(set(e.strip() for e in ext_raw.split(",") if e.strip()))
        if not extensions:
            return public.ReturnMsg(False, self._t("pick_min_1_ext"))
        unknown = [e for e in extensions if e not in spc_cfg["extensions"]]
        if unknown:
            return public.ReturnMsg(False, self._t("unknown_extensions", list=", ".join(unknown)))

        # aturan bentrok yang sama dengan Install() - static-php-cli menolak build
        # kalau swoole-hook-X dan pdo_X yang disediakannya sama-sama aktif.
        ext_set = set(extensions)
        for hook, pdo_ext in (
            ("swoole-hook-pgsql", "pdo_pgsql"),
            ("swoole-hook-sqlite", "pdo_sqlite"),
            ("swoole-hook-odbc", "pdo_odbc"),
        ):
            if hook in ext_set and pdo_ext in ext_set:
                return public.ReturnMsg(False, self._t("conflicting_extensions", hook=hook, pdo=pdo_ext))

        public.ExecShell("echo '' > %s" % self.__install_log)
        shell_cmd = "bash %s/install.sh rebuild %s %s %s" % (
            self.__plugin_dir, custom_version, ",".join(extensions), spc_version
        )
        self._add_soft_install_task("Rebuild FrankenPHP (PHP %s)" % custom_version, shell_cmd)
        return public.ReturnMsg(True, self._t("rebuild_started", spc_version=spc_version))

    def GetInstallLog(self, get):
        if not os.path.exists(self.__install_log):
            return {"log": "", "finished": False, "installed": self._is_installed()}
        content = public.ReadFile(self.__install_log) or ""
        finished = ("SUCCESS" in content) or ("gagal" in content.lower()) or ("tidak didukung" in content.lower())
        return {"log": content, "finished": finished, "installed": self._is_installed()}

    def Uninstall(self, get):
        # Bersihkan systemd unit worker standalone per-domain juga - install.sh sendiri cuma
        # tahu cara uninstall proses FrankenPHP utama, tidak tahu-menahu soal unit dinamis yang
        # dibuat per-domain oleh _apply_worker_unit().
        for s in self._get_config().get("sites", []):
            if s.get("worker_type") == "standalone":
                self._remove_worker_unit(s["domain"])
        public.ExecShell("bash %s/install.sh uninstall" % self.__plugin_dir)
        return public.ReturnMsg(True, self._t("uninstalled"))

    # ---- service control ----

    def GetServerStatus(self, get):
        if not self._is_installed():
            return {"installed": False, "running": False}
        data = {"installed": True, "running": self._service_running(), "version": self._get_version()}
        data.update(self._config_for_ui())
        data["caddyfile_drift"] = self._drift_for_ui()
        return data

    def GetCaddyfileDrift(self, get):
        """Rincian edit manual pada Caddyfile, plus diff-nya terhadap hasil generator."""
        d = self._caddyfile_drift()
        if not d:
            return {"status": True, "drift": None, "msg": self._t("drift_none")}
        diff = "\n".join(difflib.unified_diff(
            d["_expected"].splitlines(), d["_disk"].splitlines(),
            "generated from config.json", "Caddyfile on disk", lineterm="", n=2))
        return {"status": True, "drift": {k: v for k, v in d.items() if not k.startswith("_")}, "diff": diff[:200000]}

    @_locked
    def ResolveCaddyfileDrift(self, get):
        """Buang edit manual: salinannya disimpan, lalu Caddyfile dibangun ulang dari config.json."""
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        d = self._caddyfile_drift()
        if not d:
            return public.ReturnMsg(True, self._t("drift_none"))
        if not ('confirm' in get and str(get.confirm).strip() == "1"):
            return public.ReturnMsg(False, self._t("drift_confirm_required"))
        if not os.path.exists(d["backup"]):
            public.WriteFile(d["backup"], d["_disk"])
        cfg = self._get_config()
        self._drift_override = True
        try:
            ok, err = self._apply_caddyfile(cfg.get("sites", []), cfg.get("port", 8080), cfg.get("root"))
        finally:
            self._drift_override = False
        if not ok:
            return public.ReturnMsg(False, err)
        return public.ReturnMsg(True, self._t("drift_resolved", backup=d["backup"]))

    def StartService(self, get):
        public.ExecShell("systemctl start %s" % self.__service)
        time.sleep(1)
        return self.GetServerStatus(get)

    def StopService(self, get):
        public.ExecShell("systemctl stop %s" % self.__service)
        time.sleep(1)
        return self.GetServerStatus(get)

    def RestartService(self, get):
        public.ExecShell("systemctl restart %s" % self.__service)
        time.sleep(1)
        return self.GetServerStatus(get)

    # ---- config ----

    def _config_for_ui(self):
        """Salinan config untuk dikirim ke browser, TANPA hash kredensial.

        Hash argon2id bukan kata sandi, tapi tidak ada satu pun alasan browser perlu
        menerimanya - dan sekali terkirim, ia ikut nongkrong di riwayat DevTools dan
        cache siapa pun yang membuka panel. Yang dikirim hanya nama pemakainya.
        """
        cfg = json.loads(json.dumps(self._get_config()))
        for site in cfg.get("sites", []):
            site["basic_auth_users"] = [
                {"username": u.get("username", ""), "has_password": bool(u.get("hash"))}
                for u in (site.get("basic_auth_users") or [])
            ]
        return cfg

    def GetConfig(self, get):
        return self._config_for_ui()

    @_locked
    def SetConfig(self, get):
        """Atur port+root fallback, dipakai HANYA saat belum ada domain terdaftar (sites kosong)."""
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        try:
            port = int(get.port)
        except:
            return public.ReturnMsg(False, self._t("port_invalid"))
        if port < 1 or port > 65535:
            return public.ReturnMsg(False, self._t("port_range"))
        root = get.root.strip() if ('root' in get and get.root.strip()) else self.__install_dir + "/www/public"
        if not os.path.exists(root):
            return public.ReturnMsg(False, self._t("root_dir_not_found", root=root))

        cfg = self._get_config()
        sites = cfg.get("sites", [])
        if not sites:
            check = public.ExecShell("ss -tlnp 2>/dev/null | grep ':%s '" % port)
            if check and check[0] and 'frankenphp' not in check[0]:
                return public.ReturnMsg(False, self._t("port_in_use", port=port))

        ok, err = self._apply_caddyfile(sites, port, root)
        if not ok:
            return public.ReturnMsg(False, err)
        cfg["port"] = port
        cfg["root"] = root
        self._save_config(cfg)

        result = self.GetServerStatus(get)
        result["msg"] = self._t("config_saved_restarted")
        result["status"] = True
        return result

    def _build_site_fields(self, get, domain, default_root, existing=None, all_sites=None):
        """Validasi field form (mode, root, backends, lb_policy, email) -> (dict, None) atau (None, error_msg)"""
        mode = get.mode.strip() if ('mode' in get and get.mode.strip()) else "php"
        if mode not in self.__modes:
            return None, self._t("mode_unknown", mode=mode)

        email = get.email.strip() if ('email' in get and get.email.strip()) else ""
        if email and not self.__email_re.match(email):
            return None, self._t("email_format_invalid", email=email)

        force_https = str(get.force_https).strip() == "1" if 'force_https' in get else False

        # enabled is deliberately NOT a form field (see StartSite/StopSite) - it's
        # a separate quick-toggle action, carried over untouched on every normal
        # save so editing a site's config can never silently start a stopped one
        # back up (or vice versa). New sites default to enabled.
        enabled = bool((existing or {}).get("enabled", True))

        site = {"domain": domain, "mode": mode, "email": email, "force_https": force_https, "enabled": enabled}

        # Basic Auth berlaku di semua mode (php / php+WAF / proxy) - gerbangnya di depan
        # apa pun yang melayani situs itu.
        #
        # ATURAN POKOKNYA: field yang TIDAK DIKIRIM berarti "tidak diubah", bukan "matikan".
        # _build_site_fields menyusun situs dari nol pada setiap penyimpanan, jadi tanpa
        # aturan ini satu penyimpanan yang tidak membawa field Basic Auth - halaman panel
        # yang dibuka sebelum fitur ini ada, pemanggilan API dari skrip, atau formulir yang
        # gagal merender bagiannya - akan MENCABUT gerbang yang sedang melindungi situs,
        # tanpa satu pun pesan. Sudah terjadi: pgadmin.advance.web.id kehilangan gerbangnya
        # dan kembali terbuka hanya karena paranoia level-nya diubah (15 Agustus 2026).
        prev = existing or {}
        if 'basic_auth_enabled' in get:
            basic_auth_enabled = str(get.basic_auth_enabled).strip() == "1"
        else:
            basic_auth_enabled = bool(prev.get("basic_auth_enabled"))

        prev_users = prev.get("basic_auth_users", []) or []
        try:
            if 'basic_auth_users' in get:
                basic_auth_users = self._parse_basic_auth_users(get.basic_auth_users, prev_users)
            else:
                basic_auth_users = prev_users
            if 'basic_auth_paths' in get:
                basic_auth_paths = self._parse_basic_auth_paths(get.basic_auth_paths)
            else:
                basic_auth_paths = prev.get("basic_auth_paths", []) or []
        except ValueError as e:
            return None, str(e)

        # Daftar kosong pada situs yang SUDAH punya kredensial dibaca sebagai "tidak
        # dikirim", bukan "hapus semuanya". Menghapus pemakai terakhir dinyatakan dengan
        # mematikan gerbangnya, bukan dengan mengosongkan daftarnya - dan itu membuat
        # penyimpanan yang tidak ada urusannya dengan Basic Auth tidak pernah bisa
        # menggagalkan diri sendiri dengan "belum ada pemakainya".
        if basic_auth_enabled and not basic_auth_users and prev_users:
            basic_auth_users = prev_users

        if basic_auth_enabled and not basic_auth_users:
            return None, self._t("basic_auth_needs_user")

        if 'basic_auth_realm' in get:
            basic_auth_realm = get.basic_auth_realm.strip()
        else:
            basic_auth_realm = prev.get("basic_auth_realm", "") or ""

        site["basic_auth_enabled"] = basic_auth_enabled
        site["basic_auth_users"] = basic_auth_users
        site["basic_auth_paths"] = basic_auth_paths
        site["basic_auth_realm"] = basic_auth_realm

        if mode in ("waf_php", "waf_proxy"):
            engine = get.waf_engine.strip() if ('waf_engine' in get and get.waf_engine.strip()) else "on"
            if engine not in self.__waf_engines:
                return None, self._t("waf_engine_unknown", engine=engine)
            try:
                paranoia = int(get.waf_paranoia) if ('waf_paranoia' in get and str(get.waf_paranoia).strip()) else 1
            except:
                return None, self._t("paranoia_must_be_number")
            if paranoia not in self.__paranoia_range:
                return None, self._t("paranoia_range")
            try:
                threshold = int(get.waf_threshold) if ('waf_threshold' in get and str(get.waf_threshold).strip()) else 5
            except:
                return None, self._t("anomaly_threshold_must_be_number")
            if threshold < 1 or threshold > 1000:
                return None, self._t("anomaly_threshold_range")
            custom_rules = get.waf_custom_rules if 'waf_custom_rules' in get else ""
            if custom_rules and '`' in custom_rules:
                return None, self._t("custom_rule_no_backtick")
            if custom_rules and re.search(r'\bid\s*:\s*900[0-9]{3}\b', custom_rules):
                return None, self._t("custom_rule_id_reserved")
            try:
                whitelist = self._parse_ip_list(get.waf_whitelist if 'waf_whitelist' in get else "")
            except ValueError as e:
                return None, str(e)
            try:
                bypass_paths = self._parse_bypass_paths(get.waf_bypass_paths if 'waf_bypass_paths' in get else "")
            except ValueError as e:
                return None, str(e)
            try:
                blacklist_manual = self._parse_ip_list(get.waf_blacklist if 'waf_blacklist' in get else "")
            except ValueError as e:
                return None, str(e)
            try:
                allowed_methods = self._parse_methods(get.waf_allowed_methods if 'waf_allowed_methods' in get else "")
            except ValueError as e:
                return None, str(e)

            upload_filter_enabled = str(get.waf_upload_filter_enabled).strip() == "1" if 'waf_upload_filter_enabled' in get else False
            upload_filter_mode = get.waf_upload_filter_mode.strip() if ('waf_upload_filter_mode' in get and get.waf_upload_filter_mode.strip()) else "blacklist"
            if upload_filter_mode not in self.__upload_filter_modes:
                return None, self._t("upload_filter_mode_unknown", mode=upload_filter_mode)
            try:
                upload_filter_list = self._parse_upload_filter_list(get.waf_upload_filter_list if 'waf_upload_filter_list' in get else "")
            except ValueError as e:
                return None, str(e)
            if upload_filter_enabled and not upload_filter_list:
                return None, self._t("upload_filter_empty_list")

            # blacklist auto-hasil CC Defense tetap dipertahankan (jangan hilang tiap kali form disave),
            # digabung dengan yang manual & di-dedup.
            cc_auto = (existing.get("waf_blacklist_auto", []) if existing else [])
            blacklist = sorted(set(blacklist_manual) | set(cc_auto))

            cc_enabled = str(get.cc_enabled).strip() == "1" if 'cc_enabled' in get else False
            try:
                cc_threshold = int(get.cc_threshold) if ('cc_threshold' in get and str(get.cc_threshold).strip()) else 300
            except:
                return None, self._t("cc_threshold_must_be_number")
            if cc_threshold < 5 or cc_threshold > 100000:
                return None, self._t("cc_threshold_range")
            try:
                cc_window = int(get.cc_window) if ('cc_window' in get and str(get.cc_window).strip()) else 60
            except:
                return None, self._t("cc_window_must_be_number")
            if cc_window < 5 or cc_window > 3600:
                return None, self._t("cc_window_range")

            waf_autoblock_enabled = str(get.waf_autoblock_enabled).strip() == "1" if 'waf_autoblock_enabled' in get else False
            try:
                waf_autoblock_threshold = int(get.waf_autoblock_threshold) if ('waf_autoblock_threshold' in get and str(get.waf_autoblock_threshold).strip()) else 5
            except:
                return None, self._t("autoblock_threshold_must_be_number")
            if waf_autoblock_threshold < 2 or waf_autoblock_threshold > 1000:
                return None, self._t("autoblock_threshold_range")
            try:
                waf_autoblock_window = int(get.waf_autoblock_window) if ('waf_autoblock_window' in get and str(get.waf_autoblock_window).strip()) else 10
            except:
                return None, self._t("autoblock_window_must_be_number")
            if waf_autoblock_window < 1 or waf_autoblock_window > 1440:
                return None, self._t("autoblock_window_range")

            site["waf_engine"] = engine
            site["waf_paranoia"] = paranoia
            site["waf_threshold"] = threshold
            site["waf_custom_rules"] = custom_rules.strip() if custom_rules else ""
            site["waf_whitelist"] = whitelist
            site["waf_bypass_paths"] = bypass_paths
            site["waf_blacklist"] = blacklist
            site["waf_blacklist_manual"] = blacklist_manual
            site["waf_blacklist_auto"] = cc_auto
            site["waf_allowed_methods"] = allowed_methods
            site["waf_upload_filter_enabled"] = upload_filter_enabled
            site["waf_upload_filter_mode"] = upload_filter_mode
            site["waf_upload_filter_list"] = upload_filter_list
            site["cc_enabled"] = cc_enabled
            site["cc_threshold"] = cc_threshold
            site["cc_window"] = cc_window
            site["waf_autoblock_enabled"] = waf_autoblock_enabled
            site["waf_autoblock_threshold"] = waf_autoblock_threshold
            site["waf_autoblock_window"] = waf_autoblock_window

        if mode == "waf_proxy":
            try:
                backends = self._parse_backends(get.backends if 'backends' in get else "")
            except ValueError as e:
                return None, str(e)
            if not backends:
                return None, self._t("lb_backend_required")
            policy = get.lb_policy.strip() if ('lb_policy' in get and get.lb_policy.strip()) else "round_robin"
            if policy not in self.__lb_policies:
                return None, self._t("lb_policy_unknown", policy=policy)
            health_uri = get.health_uri.strip() if ('health_uri' in get and get.health_uri.strip()) else ""
            if health_uri and not health_uri.startswith("/"):
                return None, self._t("health_path_must_start_slash")
            try:
                health_interval = int(get.health_interval) if ('health_interval' in get and str(get.health_interval).strip()) else 30
            except:
                return None, self._t("health_interval_must_be_number")
            if health_interval < 5 or health_interval > 3600:
                return None, self._t("health_interval_range")
            backend_tls = str(get.backend_tls).strip() == "1" if 'backend_tls' in get else False
            backend_tls_insecure = str(get.backend_tls_insecure).strip() == "1" if 'backend_tls_insecure' in get else False
            backend_tls_server_name = get.backend_tls_server_name.strip() if ('backend_tls_server_name' in get and get.backend_tls_server_name.strip()) else ""
            if backend_tls_server_name and not self.__domain_re.match(backend_tls_server_name):
                return None, self._t("backend_sni_invalid", value=backend_tls_server_name)
            if not backend_tls:
                # Opsi turunan dinolkan saat TLS-nya mati, biar isi config.json tidak pernah
                # menjanjikan sesuatu yang tidak dikeluarkan generator Caddyfile-nya.
                backend_tls_insecure = False
                backend_tls_server_name = ""

            site["backends"] = backends
            site["lb_policy"] = policy
            site["health_uri"] = health_uri
            site["health_interval"] = health_interval
            site["backend_tls"] = backend_tls
            site["backend_tls_insecure"] = backend_tls_insecure
            site["backend_tls_server_name"] = backend_tls_server_name
        else:
            root = get.root.strip() if ('root' in get and get.root.strip()) else default_root
            dry = getattr(self, "_dry_run", False)
            if not os.path.exists(root) and not dry:
                public.ExecShell("mkdir -p '%s'" % root)
            index_path = root.rstrip("/") + "/index.php"
            if not os.path.exists(index_path) and not dry:
                public.WriteFile(index_path, "<?php\necho '<h1>' . htmlspecialchars($_SERVER['HTTP_HOST']) . ' is running</h1><p>PHP ' . PHP_VERSION . ' via FrankenPHP</p>';\n")
            site["root"] = root

            # Worker mode: script-nya lazim ada DI LUAR root (mis. Laravel Octane -
            # vendor/laravel/octane/bin/frankenphp-worker.php ada satu level di atas root
            # public/), jadi sengaja TIDAK dibatasi harus di dalam root - konsisten dengan
            # field root sendiri yang juga tidak dijail ke direktori tertentu (plugin ini
            # cuma dipakai admin server, bukan input multi-tenant tidak terpercaya).
            worker_enabled = str(get.worker_enabled).strip() == "1" if 'worker_enabled' in get else False
            worker_script = ""
            worker_num = 4
            worker_type = "embedded"
            worker_port = None
            if worker_enabled:
                worker_script = get.worker_script.strip() if ('worker_script' in get and get.worker_script.strip()) else ""
                if not worker_script:
                    return None, self._t("worker_script_required")
                if not worker_script.startswith("/"):
                    return None, self._t("worker_script_must_be_absolute")
                if not worker_script.endswith(".php"):
                    return None, self._t("worker_script_must_be_php")
                if not os.path.isfile(worker_script):
                    return None, self._t("worker_script_not_found", path=worker_script)
                try:
                    worker_num = int(get.worker_num) if ('worker_num' in get and str(get.worker_num).strip()) else 4
                except:
                    return None, self._t("worker_num_must_be_number")
                if worker_num < 1 or worker_num > 64:
                    return None, self._t("worker_num_range")

                worker_type = get.worker_type.strip() if ('worker_type' in get and get.worker_type.strip()) else "embedded"
                if worker_type not in self.__worker_types:
                    return None, self._t("worker_type_unknown", value=worker_type)
                if worker_type == "standalone":
                    reuse_port = existing.get("worker_port") if (existing and existing.get("worker_type") == "standalone") else None
                    worker_port = self._find_free_worker_port(all_sites or [], prefer=reuse_port, exclude_domain=domain)
                    if not worker_port:
                        return None, self._t("worker_port_unavailable")
            try:
                worker_env = self._parse_worker_env(get.worker_env if 'worker_env' in get else "")
            except ValueError as e:
                return None, str(e)
            site["worker_enabled"] = worker_enabled
            site["worker_script"] = worker_script
            site["worker_num"] = worker_num
            site["worker_env"] = worker_env
            site["worker_type"] = worker_type
            site["worker_port"] = worker_port

        # Field khusus-config (tidak ada di formulir panel). Aturannya sama dengan Basic
        # Auth di atas: tidak dikirim = tidak diubah. Sebelum ini situs disusun dari nol
        # dan field-field ini HILANG pada simpan pertama dari panel - skip_waf yang hilang
        # menyalakan WAF di depan backend yang tidak tahan, tls_cert yang hilang mengganti
        # sertifikat manual dengan permintaan ke Let's Encrypt.
        for key in self.__config_only_keys:
            if key in get:
                raw = str(getattr(get, key)).strip()
                if key in ("skip_waf", "force_http1"):
                    if raw == "1":
                        site[key] = True
                elif key == "max_body_size":
                    if raw:
                        if not self.__body_size_re.match(raw):
                            return None, self._t("body_size_invalid", value=raw)
                        site[key] = raw
                elif key == "root_redirect":
                    if raw:
                        if not raw.startswith("/") or any(ch in raw for ch in " \t\r\n{}"):
                            return None, self._t("root_redirect_invalid", value=raw)
                        site[key] = raw
                elif raw:
                    if not raw.startswith("/") or not os.path.isfile(raw):
                        return None, self._t("tls_file_not_found", path=raw)
                    site[key] = raw
            elif key in prev:
                site[key] = prev[key]

        return site, None

    @_locked
    def AddSite(self, get):
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        domain = get.domain.strip() if ('domain' in get and get.domain.strip()) else ""
        is_ip = self._is_ipv4_address(domain)
        if not domain or not (self.__domain_re.match(domain) or is_ip):
            return public.ReturnMsg(False, self._t("domain_format_invalid", domain=domain))
        # HSTS (force_https) di server dengan sertifikat self-signed (wajib buat IP - lihat
        # _site_block) bisa "mengunci" browser dari situs ini sampai 1 tahun begitu HSTS
        # ke-cache (browser nolak connect sama sekali ke cert yang tidak dipercaya, tidak ada
        # cara skip manual lagi kayak biasa) - terlalu berisiko buat diizinkan tanpa peringatan.
        if is_ip and str(get.force_https).strip() == "1":
            return public.ReturnMsg(False, self._t("ip_force_https_unsafe"))

        cfg = self._get_config()
        sites = cfg.get("sites", [])
        if any(s["domain"] == domain for s in sites):
            return public.ReturnMsg(False, self._t("domain_already_registered", domain=domain))

        site, err = self._build_site_fields(get, domain, self.__install_dir + "/www/" + domain, all_sites=sites)
        if err:
            return public.ReturnMsg(False, err)

        candidate_sites = sites + [site]
        ok, err = self._apply_caddyfile(candidate_sites, cfg.get("port", 8080), cfg.get("root"))
        if not ok:
            return public.ReturnMsg(False, err)
        if site.get("worker_type") == "standalone":
            self._apply_worker_unit(site)
        cfg["sites"] = candidate_sites
        self._save_config(cfg)

        result = self.GetServerStatus(get)
        result["msg"] = self._t("site_added_ip" if is_ip else "site_added", domain=domain)
        result["status"] = True
        return result

    # ---- WAF exceptions: friendly builder on top of the raw waf_custom_rules
    # textarea. Each exception is stored as a plain SecRule appended to that
    # same field (so it survives through the existing _waf_block()/
    # _apply_caddyfile() machinery untouched), wrapped in a recognizable
    # comment marker so it can be listed/removed again without needing a
    # separate storage format. Anything a user already typed into the raw
    # textarea by hand is left alone - it just has to come BEFORE the first
    # marker line, since removal only reconstructs marker blocks.
    __waf_exc_marker_re = re.compile(
        r'# --- exception:(?P<id>\d+) note:"(?P<note>(?:[^"\\]|\\.)*)" ---\n'
        r'(?P<body>.*?)(?=\n# --- exception:\d+ note:|\Z)',
        re.DOTALL
    )
    __waf_exc_name_re = re.compile(r'^[A-Za-z0-9_.\[\]-]+$')

    def _next_waf_exception_id(self, all_sites):
        # Coraza compiles every site's rules into one shared WAF engine, so
        # SecRule ids must be unique ACROSS ALL SITES, not just within the
        # site being edited - scanning only the current site's rules let two
        # different domains both pick the same "next free" id independently.
        # The starting point also has to clear OWASP CRS's own reserved id
        # space (900000-999999, e.g. REQUEST-901-INITIALIZATION.conf's
        # 901001) - colliding with a real CRS rule id fails the same way
        # ("duplicated rule id") even though nothing here allocated it.
        # 1000000+ is the conventional "local rules" range recommended by
        # CRS docs, safely clear of that reserved space.
        used = set()
        for s in (all_sites or []):
            rules_text = s.get("waf_custom_rules", "") or ""
            used.update(int(m.group('id')) for m in self.__waf_exc_marker_re.finditer(rules_text))
        candidate = 1000000
        while candidate in used:
            candidate += 1
        return candidate

    def ListWafExceptions(self, get):
        domain = get.domain.strip() if 'domain' in get else ""
        cfg = self._get_config()
        sites = cfg.get("sites", [])
        site = next((s for s in sites if s["domain"] == domain), None)
        if site is None:
            return public.ReturnMsg(False, self._t("domain_not_found", domain=domain))
        rules_text = site.get("waf_custom_rules", "") or ""
        items = [
            {
                "id": int(m.group('id')),
                "note": m.group('note').replace('\\"', '"'),
                "rule": m.group('body').strip(),
            }
            for m in self.__waf_exc_marker_re.finditer(rules_text)
        ]
        items.sort(key=lambda x: x["id"])
        return {"status": True, "exceptions": items}

    @_locked
    def AddWafException(self, get):
        domain = get.domain.strip() if 'domain' in get else ""
        path_pattern = get.path_pattern.strip() if 'path_pattern' in get else ""
        fields_raw = get.fields.strip() if 'fields' in get else ""
        tag = (get.tag.strip() if 'tag' in get else "") or "OWASP_CRS"
        note = get.note.strip() if 'note' in get else ""

        if not domain:
            return public.ReturnMsg(False, self._t("domain_required"))
        if not path_pattern:
            return public.ReturnMsg(False, self._t("waf_exc_path_required"))
        fields = [f.strip() for f in fields_raw.split(",") if f.strip()]
        if not fields:
            return public.ReturnMsg(False, self._t("waf_exc_fields_required"))
        if not self.__waf_exc_name_re.match(tag):
            return public.ReturnMsg(False, self._t("waf_exc_invalid_tag"))
        for f in fields:
            if not self.__waf_exc_name_re.match(f):
                return public.ReturnMsg(False, self._t("waf_exc_invalid_field", field=f))
        try:
            re.compile(path_pattern)
        except re.error as e:
            return public.ReturnMsg(False, self._t("waf_exc_invalid_pattern", err=str(e)))

        cfg = self._get_config()
        sites = cfg.get("sites", [])
        idx = next((i for i, s in enumerate(sites) if s["domain"] == domain), None)
        if idx is None:
            return public.ReturnMsg(False, self._t("domain_not_found", domain=domain))

        site = dict(sites[idx])
        existing = site.get("waf_custom_rules", "") or ""
        rule_id = self._next_waf_exception_id(sites)

        # Each continued line inside a quoted SecLang actions string needs a
        # trailing backslash before the newline - a bare "," + newline
        # silently breaks the action list (Coraza rejects the whole rule as
        # "invalid actions for rule with operator" at config-apply time,
        # caught by _apply_caddyfile()'s validation before anything is
        # written, but still worth getting right the first time).
        targets = ",\\\n".join(
            '\t\t\t\tctl:ruleRemoveTargetByTag=%s;ARGS:%s' % (tag, f) for f in fields
        )
        safe_note = (note or ("Exception %d" % rule_id)).replace('"', '\\"')
        block = (
            '# --- exception:%d note:"%s" ---\n'
            '\t\t\tSecRule REQUEST_FILENAME "@rx %s" \\\n'
            '\t\t\t\t"id:%d,phase:1,pass,nolog,\\\n'
            '%s"'
        ) % (rule_id, safe_note, path_pattern, rule_id, targets)

        new_rules = (existing.rstrip() + "\n\n" + block).strip() if existing.strip() else block
        site["waf_custom_rules"] = new_rules

        candidate_sites = list(sites)
        candidate_sites[idx] = site
        ok, err = self._apply_caddyfile(candidate_sites, cfg.get("port", 8080), cfg.get("root"))
        if not ok:
            return public.ReturnMsg(False, err)

        cfg["sites"] = candidate_sites
        self._save_config(cfg)
        return {"status": True, "msg": self._t("waf_exc_added"), "id": rule_id}

    @_locked
    def RemoveWafException(self, get):
        domain = get.domain.strip() if 'domain' in get else ""
        try:
            rule_id = int(get.id)
        except Exception:
            return public.ReturnMsg(False, self._t("waf_exc_invalid_id"))

        cfg = self._get_config()
        sites = cfg.get("sites", [])
        idx = next((i for i, s in enumerate(sites) if s["domain"] == domain), None)
        if idx is None:
            return public.ReturnMsg(False, self._t("domain_not_found", domain=domain))

        site = dict(sites[idx])
        existing = site.get("waf_custom_rules", "") or ""

        matches = list(self.__waf_exc_marker_re.finditer(existing))
        if not any(int(m.group('id')) == rule_id for m in matches):
            return public.ReturnMsg(False, self._t("waf_exc_not_found"))

        first_marker_start = matches[0].start() if matches else len(existing)
        prefix = existing[:first_marker_start].strip()
        kept_blocks = [
            '# --- exception:%s note:"%s" ---\n%s' % (m.group('id'), m.group('note'), m.group('body').strip())
            for m in matches if int(m.group('id')) != rule_id
        ]
        new_rules = "\n\n".join(([prefix] if prefix else []) + kept_blocks)
        site["waf_custom_rules"] = new_rules

        candidate_sites = list(sites)
        candidate_sites[idx] = site
        ok, err = self._apply_caddyfile(candidate_sites, cfg.get("port", 8080), cfg.get("root"))
        if not ok:
            return public.ReturnMsg(False, err)

        cfg["sites"] = candidate_sites
        self._save_config(cfg)
        return {"status": True, "msg": self._t("waf_exc_removed")}

    @_locked
    def UpdateSite(self, get):
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        domain = get.domain.strip() if 'domain' in get else ""

        cfg = self._get_config()
        sites = cfg.get("sites", [])
        idx = next((i for i, s in enumerate(sites) if s["domain"] == domain), None)
        if idx is None:
            return public.ReturnMsg(False, self._t("domain_not_found", domain=domain))

        if self._is_ipv4_address(domain) and str(get.force_https).strip() == "1":
            return public.ReturnMsg(False, self._t("ip_force_https_unsafe"))

        old_site = sites[idx]
        site, err = self._build_site_fields(get, domain, self.__install_dir + "/www/" + domain, existing=old_site, all_sites=sites)
        if err:
            return public.ReturnMsg(False, err)

        candidate_sites = list(sites)
        candidate_sites[idx] = site
        ok, err = self._apply_caddyfile(candidate_sites, cfg.get("port", 8080), cfg.get("root"))
        if not ok:
            return public.ReturnMsg(False, err)
        was_standalone = old_site.get("worker_type") == "standalone"
        now_standalone = site.get("worker_type") == "standalone"
        if was_standalone and not now_standalone:
            self._remove_worker_unit(domain)
        elif now_standalone:
            self._apply_worker_unit(site)
        cfg["sites"] = candidate_sites
        self._save_config(cfg)

        result = self.GetServerStatus(get)
        result["msg"] = self._t("domain_config_updated", domain=domain)
        result["status"] = True
        return result

    @_locked
    def RemoveSite(self, get):
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        domain = get.domain.strip() if 'domain' in get else ""
        cfg = self._get_config()
        sites = cfg.get("sites", [])
        old_site = next((s for s in sites if s["domain"] == domain), None)
        new_sites = [s for s in sites if s["domain"] != domain]
        if len(new_sites) == len(sites):
            return public.ReturnMsg(False, self._t("domain_not_found", domain=domain))

        ok, err = self._apply_caddyfile(new_sites, cfg.get("port", 8080), cfg.get("root"))
        if not ok:
            return public.ReturnMsg(False, err)
        if old_site and old_site.get("worker_type") == "standalone":
            self._remove_worker_unit(domain)
        cfg["sites"] = new_sites
        self._save_config(cfg)

        result = self.GetServerStatus(get)
        result["msg"] = self._t("site_removed", domain=domain)
        result["status"] = True
        return result

    @_locked
    def _set_site_enabled(self, get, enabled):
        """Shared body of StartSite/StopSite - toggles ONE domain's block in the
        shared Caddyfile and reloads (not restarts) FrankenPHP, so every other
        domain being served by this same process keeps running the whole time.
        A standalone worker unit (if this site has one) is stopped/started
        alongside it, but never removed - StartSite brings the exact same
        process back rather than regenerating its unit file."""
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        domain = get.domain.strip() if 'domain' in get else ""

        cfg = self._get_config()
        sites = cfg.get("sites", [])
        idx = next((i for i, s in enumerate(sites) if s["domain"] == domain), None)
        if idx is None:
            return public.ReturnMsg(False, self._t("domain_not_found", domain=domain))

        site = sites[idx]
        already = bool(site.get("enabled", True)) == enabled
        if already:
            key = "site_already_started" if enabled else "site_already_stopped"
            result = self.GetServerStatus(get)
            result["msg"] = self._t(key, domain=domain)
            result["status"] = True
            return result

        new_site = dict(site)
        new_site["enabled"] = enabled
        candidate_sites = list(sites)
        candidate_sites[idx] = new_site

        ok, err = self._apply_caddyfile(candidate_sites, cfg.get("port", 8080), cfg.get("root"))
        if not ok:
            return public.ReturnMsg(False, err)

        if site.get("worker_type") == "standalone":
            unit_name = self._worker_unit_name(domain)
            action = "start" if enabled else "stop"
            public.ExecShell("systemctl %s %s >/dev/null 2>&1" % (action, unit_name))

        cfg["sites"] = candidate_sites
        self._save_config(cfg)

        result = self.GetServerStatus(get)
        result["msg"] = self._t("site_started" if enabled else "site_stopped", domain=domain)
        result["status"] = True
        return result

    def StartSite(self, get):
        return self._set_site_enabled(get, True)

    def StopSite(self, get):
        return self._set_site_enabled(get, False)

    # ---- on-demand TLS ----

    def GetOnDemandTls(self, get):
        od = self._get_config().get("on_demand_tls") or {}
        return {"status": True, "on_demand_tls": {
            "enabled": bool(od.get("enabled")),
            "ask": od.get("ask", ""),
            "template": od.get("template", ""),
        }}

    @_locked
    def SetOnDemandTls(self, get):
        """Aktifkan/matikan on-demand TLS: tambah `on_demand_tls { ask <url> }` ke blok global
        dan blok catch-all `https://` yang disalin dari situs `template`. Hanya host yang
        dijawab 200 oleh `ask` yang akan mendapat sertifikat."""
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        enabled = str(get.enabled).strip() == "1" if 'enabled' in get else False
        ask = get.ask.strip() if 'ask' in get else ""
        template = get.template.strip() if 'template' in get else ""

        cfg = self._get_config()
        sites = cfg.get("sites", [])
        if enabled:
            if not ask.startswith("https://") or any(c in ask for c in ' \t\r\n"{}`'):
                return public.ReturnMsg(False, "Ask URL must start with https:// and contain no spaces or quotes")
            if not any(s.get("domain") == template for s in sites):
                return public.ReturnMsg(False, self._t("domain_not_found", domain=template))

        previous = cfg.get("on_demand_tls")
        cfg["on_demand_tls"] = {"enabled": enabled, "ask": ask, "template": template}
        self._save_config(cfg)
        ok, err = self._apply_caddyfile(sites, cfg.get("port", 8080), cfg.get("root"))
        if not ok:
            if previous is None:
                cfg.pop("on_demand_tls", None)
            else:
                cfg["on_demand_tls"] = previous
            self._save_config(cfg)
            return public.ReturnMsg(False, err)

        result = self.GetServerStatus(get)
        result["msg"] = "On-demand TLS %s" % ("enabled" if enabled else "disabled")
        result["status"] = True
        return result

    # ---- logs ----

    def GetLog(self, get):
        shell = public.ExecShell("journalctl -u %s -n 200 --no-pager" % self.__service)
        return {"log": shell[0] if shell and shell[0] else ""}

    def GetSiteLog(self, get):
        domain = get.domain.strip() if ('domain' in get and get.domain.strip()) else ""
        if not domain:
            return self.GetLog(get)
        logfile = "%s/logs/access-%s.log" % (self.__install_dir, domain)
        if not os.path.exists(logfile):
            return {"log": self._t("no_log_for_domain")}
        shell = public.ExecShell("tail -n 300 '%s'" % logfile)
        return {"log": shell[0] if shell and shell[0] else ""}

    __waf_id_re = re.compile(r'\[id\s+"([^"]*)"\]')
    __waf_msg_re = re.compile(r'\[msg\s+"((?:[^"\\]|\\.)*)"\]')
    __waf_sev_re = re.compile(r'\[severity\s+"([^"]*)"\]')
    __waf_tag_re = re.compile(r'\[tag\s+"([^"]*)"\]')
    __waf_uid_re = re.compile(r'\[unique_id\s+"([^"]*)"\]')
    # Isi [data "..."] Coraza: potongan yang BENAR-BENAR cocok, mis.
    # `Matched Data: GET, found within ARGS:waf_allowed_methods: GET,POST,PUT,DELETE`.
    # Ini satu-satunya keterangan yang bisa membedakan serangan sungguhan dari salah
    # tangkap; nama rule saja ("Unix Command Injection") terdengar sama untuk keduanya.
    __waf_data_re = re.compile(r'\[data\s+"((?:[^"\\]|\\.)*)"\]')
    __waf_score_re = re.compile(r'Total Score:\s*(\d+)')

    def _get_waf_events(self, domain=None, limit=20000):
        """Ambil & parse event WAF terstruktur dari journal, dikorelasikan via unique_id.
        domain=None -> semua domain (dipakai untuk agregat overview)."""
        shell = public.ExecShell(
            "journalctl -u %s --no-pager -o cat -n %d | grep -F 'http.handlers.waf'" % (self.__service, limit)
        )
        lines = (shell[0] or "").splitlines() if shell else []

        details_by_id = {}
        summaries = []

        for line in lines:
            try:
                obj = json.loads(line)
            except:
                continue
            msg = obj.get("msg", "")
            if msg == "WAF rule violation detected":
                if domain is None or obj.get("hostname") == domain:
                    summaries.append(obj)
                continue
            uid_m = self.__waf_uid_re.search(msg)
            if not uid_m:
                continue
            uid = uid_m.group(1)
            score_m = self.__waf_score_re.search(msg)
            if score_m:
                details_by_id.setdefault(uid, {})["score"] = score_m.group(1)
                continue
            id_m = self.__waf_id_re.search(msg)
            if not id_m:
                continue
            entry = details_by_id.setdefault(uid, {})
            entry.setdefault("rules", []).append({
                "id": id_m.group(1),
                "msg": (self.__waf_msg_re.search(msg).group(1) if self.__waf_msg_re.search(msg) else ""),
                "data": (self.__waf_data_re.search(msg).group(1) if self.__waf_data_re.search(msg) else ""),
                "severity": (self.__waf_sev_re.search(msg).group(1) if self.__waf_sev_re.search(msg) else ""),
                "tags": self.__waf_tag_re.findall(msg),
            })

        events = []
        for s in summaries:
            uid = s.get("unique_id", "")
            d = details_by_id.get(uid, {})
            rules = d.get("rules", [])
            top_rule = rules[0] if rules else None
            category = "OTHER"
            for r in rules:
                tag = next((t for t in r.get("tags", []) if t.startswith("attack-")), None)
                if tag:
                    category = tag.replace("attack-", "").upper()
                    break
            events.append({
                "ts": s.get("ts"),
                "domain": s.get("hostname", ""),
                "client_ip": (s.get("client_ip") or "").split(":")[0],
                "uri": s.get("uri", ""),
                "score": d.get("score", ""),
                "rule_count": len(rules),
                "rule_id": top_rule["id"] if top_rule else "",
                "message": top_rule["msg"] if top_rule else "Rule violation",
                "matched_data": top_rule.get("data", "") if top_rule else "",
                "severity": top_rule["severity"] if top_rule else "",
                "category": category,
                "unique_id": uid,
            })
        return events

    def GetWafEvents(self, get):
        """Event WAF terstruktur untuk satu domain (dipakai tab Keamanan per-domain).
        Filter opsional: ip (substring client_ip), ref (substring unique_id, case-insensitive),
        ts_from/ts_to (unix epoch detik, batas waktu kejadian)."""
        domain = get.domain.strip() if ('domain' in get and get.domain.strip()) else ""
        if not domain:
            return public.ReturnMsg(False, self._t("domain_required"))

        ip_filter = get.ip.strip() if ('ip' in get and get.ip.strip()) else ""
        ref_filter = get.ref.strip().lower() if ('ref' in get and get.ref.strip()) else ""
        try:
            ts_from = float(get.ts_from) if ('ts_from' in get and str(get.ts_from).strip()) else None
        except:
            ts_from = None
        try:
            ts_to = float(get.ts_to) if ('ts_to' in get and str(get.ts_to).strip()) else None
        except:
            ts_to = None

        # Nomor ref itu unik lintas domain, dan halaman 403 yang dilihat
        # pengunjung HANYA menyebut ref - bukan domainnya. Kalau pencarian ref
        # tetap dikunci ke domain yang kebetulan sedang dipilih, orang yang
        # memegang ref harus menebak tab mana yang benar, dan yang salah tebak
        # akan yakin datanya hilang. Jadi khusus pencarian ref, cari ke semua
        # domain; kolom domain pada hasil yang menunjukkan asalnya.
        events = self._get_waf_events(None if ref_filter else domain)
        if ip_filter:
            events = [e for e in events if ip_filter in (e.get("client_ip") or "")]
        if ref_filter:
            events = [e for e in events if ref_filter in (e.get("unique_id") or "").lower()]
        if ts_from is not None:
            events = [e for e in events if (e.get("ts") or 0) >= ts_from]
        if ts_to is not None:
            events = [e for e in events if (e.get("ts") or 0) <= ts_to]

        filtered = bool(ip_filter or ref_filter or ts_from is not None or ts_to is not None)
        events = events[-1000:] if filtered else events[-300:]
        events.reverse()
        return {"status": True, "events": events, "count": len(events)}

    # ---- load balancer ----

    def CheckBackendHealth(self, get):
        domain = get.domain.strip() if ('domain' in get and get.domain.strip()) else ""
        cfg = self._get_config()
        site = next((s for s in cfg.get("sites", []) if s["domain"] == domain), None)
        if not site or site.get("mode") != "waf_proxy":
            return public.ReturnMsg(False, self._t("domain_not_found_or_not_lb"))

        path = site.get("health_uri") or "/"
        # Skema pengecekan HARUS mengikuti setelan backend_tls situsnya. Kalau tidak, backend
        # TLS selalu dicek lewat HTTP polos dan dilaporkan sehat berdasarkan 302 balasannya -
        # alat diagnosanya sendiri yang jadi berbohong, persis di kasus yang paling butuh
        # diagnosa (lihat _backend_transport_block).
        scheme = "https" if site.get("backend_tls") else "http"
        insecure = " -k" if site.get("backend_tls_insecure") else ""
        results = []
        for b in site.get("backends", []):
            shell = public.ExecShell(
                "curl -s%s -o /dev/null -w '%%{http_code}|%%{time_total}' --max-time 3 '%s://%s%s'" % (insecure, scheme, b, path)
            )
            out = (shell[0] or "").strip() if shell else ""
            healthy = False
            code = 0
            time_ms = None
            try:
                code_s, t_s = out.split("|")
                code = int(code_s)
                time_ms = round(float(t_s) * 1000)
                healthy = 200 <= code < 400
            except:
                pass
            results.append({"backend": b, "healthy": healthy, "code": code, "time_ms": time_ms})

        return {"status": True, "path": path, "results": results}

    # ---- CC defense (deteksi flood berbasis scan access log, karena Coraza tidak
    # dukung collection IP/persisten untuk rate-limit asli - lihat catatan _waf_block) &
    # WAF Auto-Block (deteksi IP yang berkali-kali melanggar rule WAF, terlepas dari
    # volume request mentahnya - menangkap serangan low-and-slow yang lolos dari CC Defense) ----

    def _scan_cc_for_site(self, site):
        """Scan access log domain ini, hitung request/IP dalam window cc_window detik terakhir.
        Return list IP baru yang melebihi cc_threshold (exclude yang sudah whitelist/auto-blacklist)."""
        if not site.get("cc_enabled"):
            return []
        domain = site["domain"]
        window = site.get("cc_window", 60)
        threshold = site.get("cc_threshold", 300)
        logfile = "%s/logs/access-%s.log" % (self.__install_dir, domain)
        if not os.path.exists(logfile):
            return []
        shell = public.ExecShell("tail -n 20000 '%s'" % logfile)
        lines = (shell[0] or "").splitlines() if shell else []
        now = time.time()
        counts = {}
        for line in lines:
            try:
                obj = json.loads(line)
            except:
                continue
            ts = obj.get("ts")
            if ts is None or (now - ts) > window or (now - ts) < 0:
                continue
            ip = ((obj.get("request") or {}).get("client_ip") or "")
            if not ip:
                continue
            counts[ip] = counts.get(ip, 0) + 1
        skip = set(site.get("waf_whitelist", [])) | set(site.get("waf_blacklist_auto", [])) | self._admin_ips()
        return [ip for ip, c in counts.items() if c >= threshold and ip not in skip]

    def _scan_waf_autoblock_for_site(self, site):
        """Scan event pelanggaran WAF domain ini (via _get_waf_events), hitung pelanggaran/IP
        dalam window waf_autoblock_window menit terakhir. Return list IP baru yang melebihi
        waf_autoblock_threshold (exclude yang sudah whitelist/auto-blacklist). Beda dengan CC
        Defense: ini menghitung PELANGGARAN RULE WAF, bukan volume request mentah - jadi bisa
        menangkap serangan berulang yang volumenya terlalu kecil untuk kena threshold CC Defense."""
        if not site.get("waf_autoblock_enabled") or site.get("mode") not in ("waf_php", "waf_proxy"):
            return []
        domain = site["domain"]
        window_min = site.get("waf_autoblock_window", 10)
        threshold = site.get("waf_autoblock_threshold", 5)
        events = self._get_waf_events(domain)
        now = time.time()
        since = now - window_min * 60
        counts = {}
        for e in events:
            ts = e.get("ts")
            if ts is None or ts < since:
                continue
            ip = e.get("client_ip", "")
            if not ip:
                continue
            counts[ip] = counts.get(ip, 0) + 1
        skip = set(site.get("waf_whitelist", [])) | set(site.get("waf_blacklist_auto", [])) | self._admin_ips()
        return [ip for ip, c in counts.items() if c >= threshold and ip not in skip]

    def _merge_auto_blacklist(self, found):
        """Gabungkan IP hasil scan ke blacklist otomatis. found = {domain: set(ip)}.

        Scan-nya lama (puluhan detik di server ramai) dan sengaja dijalankan DI LUAR kunci;
        yang di dalam kunci hanya baca-ulang + gabung + tulis. Sebelum ini timer membaca
        config.json, scan, lalu menulis balik salinan lamanya - perubahan apa pun yang
        disimpan selama scan berjalan (situs baru, aturan baru) ikut terhapus.
        Return (ok, err, changed).
        """
        try:
            with self._config_lock():
                if not self._config_parse_ok():
                    return False, self._t("config_unreadable"), False
                cfg = self._get_config()
                sites = cfg.get("sites", [])
                candidate_sites = []
                changed = False
                for site in sites:
                    offenders = set(found.get(site.get("domain"), ()))
                    new_auto = sorted(set(site.get("waf_blacklist_auto", [])) | offenders)
                    if offenders and new_auto != sorted(site.get("waf_blacklist_auto", [])):
                        site = dict(site)
                        site["waf_blacklist_auto"] = new_auto
                        site["waf_blacklist"] = sorted(set(site.get("waf_blacklist_manual", [])) | set(new_auto))
                        changed = True
                    candidate_sites.append(site)
                if not changed:
                    return True, None, False
                ok, err = self._apply_caddyfile(candidate_sites, cfg.get("port", 8080), cfg.get("root"))
                if not ok:
                    return False, err, False
                cfg["sites"] = candidate_sites
                self._save_config(cfg)
                return True, None, True
        except _ConfigBusy:
            return False, self._t("config_busy"), False

    def ScanCC(self, get):
        """Trigger scan manual untuk satu domain (dipanggil dari tombol UI) - jalankan kedua
        mekanisme deteksi: CC Defense (flood volume request) dan WAF Auto-Block (pelanggaran
        WAF berulang), lalu gabungkan hasilnya ke blacklist otomatis."""
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        domain = get.domain.strip() if ('domain' in get and get.domain.strip()) else ""
        site = next((s for s in self._get_config().get("sites", []) if s["domain"] == domain), None)
        if site is None:
            return public.ReturnMsg(False, self._t("domain_not_found", domain=domain))
        if not site.get("cc_enabled") and not site.get("waf_autoblock_enabled"):
            return public.ReturnMsg(False, self._t("cc_waf_autoblock_not_enabled"))

        cc_offenders = self._scan_cc_for_site(site)
        waf_offenders = self._scan_waf_autoblock_for_site(site)
        offenders = sorted(set(cc_offenders) | set(waf_offenders))
        if not offenders:
            return {"status": True, "msg": self._t("no_ip_over_threshold"), "offenders": []}

        ok, err, _changed = self._merge_auto_blacklist({domain: set(offenders)})
        if not ok:
            return public.ReturnMsg(False, err)

        parts = []
        if cc_offenders:
            parts.append("%d IP karena flood (>= %s request/%ss)" % (len(cc_offenders), site.get("cc_threshold", 300), site.get("cc_window", 60)))
        if waf_offenders:
            parts.append("%d IP karena serangan WAF berulang (>= %s pelanggaran/%smenit)" % (len(waf_offenders), site.get("waf_autoblock_threshold", 5), site.get("waf_autoblock_window", 10)))
        return {
            "status": True,
            "msg": self._t("ip_auto_blocked", count=len(offenders), detail="; ".join(parts)),
            "offenders": offenders,
        }

    def ScanAllCC(self):
        """Scan semua domain yang mengaktifkan cc_enabled dan/atau waf_autoblock_enabled.
        Dipanggil dari systemd timer, bukan AJAX (tanpa param get)."""
        found = {}
        for site in self._get_config().get("sites", []):
            if site.get("cc_enabled") or site.get("waf_autoblock_enabled"):
                offenders = set(self._scan_cc_for_site(site)) | set(self._scan_waf_autoblock_for_site(site))
                if offenders:
                    found[site["domain"]] = offenders
        if not found:
            return True
        ok, err, _changed = self._merge_auto_blacklist(found)
        if not ok:
            # Jalan dari timer: tidak ada yang membaca nilai balik, jadi tulis ke journal.
            sys.stderr.write("frankenphp cc-defense: blacklist NOT applied: %s\n" % err)
        return ok

    @_locked
    def ClearCCBlacklist(self, get):
        """Bersihkan IP hasil auto-block CC Defense untuk satu domain (blacklist manual tetap dipertahankan)."""
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        domain = get.domain.strip() if ('domain' in get and get.domain.strip()) else ""
        cfg = self._get_config()
        sites = cfg.get("sites", [])
        idx = next((i for i, s in enumerate(sites) if s["domain"] == domain), None)
        if idx is None:
            return public.ReturnMsg(False, self._t("domain_not_found", domain=domain))
        site = sites[idx]
        if not site.get("waf_blacklist_auto"):
            return {"status": True, "msg": self._t("no_autoblock_to_clear")}

        new_site = dict(site)
        cleared_count = len(site.get("waf_blacklist_auto", []))
        new_site["waf_blacklist_auto"] = []
        new_site["waf_blacklist"] = sorted(set(site.get("waf_blacklist_manual", [])))
        candidate_sites = list(sites)
        candidate_sites[idx] = new_site
        ok, err = self._apply_caddyfile(candidate_sites, cfg.get("port", 8080), cfg.get("root"))
        if not ok:
            return public.ReturnMsg(False, err)
        cfg["sites"] = candidate_sites
        self._save_config(cfg)
        return {"status": True, "msg": self._t("autoblock_cleared", count=cleared_count)}

    @_locked
    def UnblockIp(self, get):
        """Keluarkan SATU IP dari blacklist (manual maupun hasil auto-block CC
        Defense/WAF Auto-Block) untuk satu domain -- untuk baris event WAF yang
        blok-nya berasal dari rule IP blacklist (id:900600), bukan dari rule
        kategori/path tertentu. Exception builder (AddWafException) tidak bisa
        menolong kasus ini: itu mengecualikan KATEGORI RULE pada SATU PATH,
        sementara blok IP terjadi di phase 1 sebelum path/kategori mana pun
        dievaluasi -- exception path+kategori apa pun tidak akan pernah dicek."""
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        domain = get.domain.strip() if ('domain' in get and get.domain.strip()) else ""
        ip = get.ip.strip() if ('ip' in get and get.ip.strip()) else ""
        if not ip:
            return public.ReturnMsg(False, self._t("ip_required"))
        cfg = self._get_config()
        sites = cfg.get("sites", [])
        idx = next((i for i, s in enumerate(sites) if s["domain"] == domain), None)
        if idx is None:
            return public.ReturnMsg(False, self._t("domain_not_found", domain=domain))
        site = sites[idx]
        manual = list(site.get("waf_blacklist_manual", []))
        auto = list(site.get("waf_blacklist_auto", []))
        if ip not in manual and ip not in auto:
            return {"status": True, "msg": self._t("ip_not_in_blacklist", ip=ip)}

        new_site = dict(site)
        new_site["waf_blacklist_manual"] = [x for x in manual if x != ip]
        new_site["waf_blacklist_auto"] = [x for x in auto if x != ip]
        new_site["waf_blacklist"] = sorted(set(new_site["waf_blacklist_manual"]) | set(new_site["waf_blacklist_auto"]))
        candidate_sites = list(sites)
        candidate_sites[idx] = new_site
        ok, err = self._apply_caddyfile(candidate_sites, cfg.get("port", 8080), cfg.get("root"))
        if not ok:
            return public.ReturnMsg(False, err)
        cfg["sites"] = candidate_sites
        self._save_config(cfg)
        return {"status": True, "msg": self._t("ip_unblocked", ip=ip)}

    # ---- statistik website (collector: access log -> SQLite, incremental) ----

    def _stats_ua_category(self, ua):
        if not ua:
            return "Unknown"
        u = ua.lower()
        if 'googlebot' in u:
            return 'Googlebot'
        if 'bingbot' in u:
            return 'Bingbot'
        if re.search(r'bot|crawler|spider|slurp|monitor|uptime|pingdom|ahrefs|semrush|facebookexternalhit', u):
            return 'Bot/Crawler lain'
        if 'curl/' in u or 'wget/' in u or 'python-requests' in u or 'okhttp' in u or 'go-http-client' in u:
            return 'Script/CLI'
        if 'edg/' in u:
            return 'Edge'
        if 'opr/' in u or ' opera' in u:
            return 'Opera'
        if 'chrome/' in u:
            return 'Chrome'
        if 'firefox/' in u:
            return 'Firefox'
        if 'safari/' in u:
            return 'Safari'
        return 'Lainnya'

    def _stats_duration_bucket(self, d):
        if d < 0.1:
            return '<100ms'
        if d < 0.3:
            return '100-300ms'
        if d < 1.0:
            return '300ms-1s'
        if d < 3.0:
            return '1-3s'
        return '>3s'

    def _collect_stats_for_domain(self, conn, domain):
        """Parse baris BARU (dari byte_offset terakhir) di access log domain ini, agregasi ke
        SQLite. Rotation-aware: kalau inode berubah atau ukuran file < offset tersimpan
        (logrotate copytruncate), mulai baca dari awal file baru."""
        logfile = "%s/logs/access-%s.log" % (self.__install_dir, domain)
        if not os.path.exists(logfile):
            return 0
        st = os.stat(logfile)
        row = conn.execute("SELECT file_inode, byte_offset FROM log_offsets WHERE domain=?", (domain,)).fetchone()
        offset = 0
        if row and row[0] == st.st_ino and row[1] <= st.st_size:
            offset = row[1]

        hourly = {}
        dayips = set()
        dims = {}
        buckets = {}
        request_rows = []
        processed = 0
        new_offset = offset

        with open(logfile, 'r', errors='replace') as f:
            f.seek(offset)
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except:
                    continue
                if obj.get('msg') != 'handled request':
                    continue
                ts = obj.get('ts')
                if ts is None:
                    continue
                req = obj.get('request') or {}
                ip = req.get('client_ip') or ''
                method = req.get('method') or '-'
                uri = (req.get('uri') or '/').split('?')[0][:300]
                proto = req.get('proto') or '-'
                tls = req.get('tls') or {}
                tls_ver = {769: 'TLS1.0', 770: 'TLS1.1', 771: 'TLS1.2', 772: 'TLS1.3'}.get(tls.get('version'), '') if tls else ''
                headers = req.get('headers') or {}
                ua = (headers.get('User-Agent') or headers.get('user-agent') or [''])[0]
                ref = (headers.get('Referer') or headers.get('referer') or [''])[0]
                status = obj.get('status') or 0
                size = obj.get('size') or 0
                duration = obj.get('duration') or 0

                hour_ts = int(ts // 3600) * 3600
                day = time.strftime('%Y-%m-%d', time.gmtime(ts))

                h = hourly.setdefault(hour_ts, {'requests': 0, 'bytes_total': 0, 'duration_sum': 0.0, 'duration_count': 0, 'status_2xx': 0, 'status_3xx': 0, 'status_4xx': 0, 'status_5xx': 0})
                h['requests'] += 1
                h['bytes_total'] += size
                h['duration_sum'] += duration
                h['duration_count'] += 1
                if 200 <= status < 300:
                    h['status_2xx'] += 1
                elif 300 <= status < 400:
                    h['status_3xx'] += 1
                elif 400 <= status < 500:
                    h['status_4xx'] += 1
                elif status >= 500:
                    h['status_5xx'] += 1

                if ip:
                    dayips.add((day, ip))

                def bump(dim, value):
                    if not value:
                        return
                    key = (day, dim, value[:300])
                    dims[key] = dims.get(key, 0) + 1
                bump('uri', uri)
                bump('referrer', ref if ref else '(langsung)')
                bump('method', method)
                bump('protocol', proto)
                if tls_ver:
                    bump('tls_version', tls_ver)
                bump('ua_category', self._stats_ua_category(ua))
                bump('status_code', str(status))

                bkey = (day, self._stats_duration_bucket(duration))
                buckets[bkey] = buckets.get(bkey, 0) + 1

                full_uri = (req.get('uri') or '/')[:500]
                request_rows.append((domain, ts, ip, method, full_uri, status, size, duration, ua[:300], ref[:300]))

                processed += 1
            new_offset = f.tell()

        if processed:
            cur = conn.cursor()
            for hour_ts, h in hourly.items():
                cur.execute(
                    "INSERT INTO hourly_stats (domain,hour_ts,requests,bytes_total,duration_sum,duration_count,status_2xx,status_3xx,status_4xx,status_5xx) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(domain,hour_ts) DO UPDATE SET "
                    "requests=requests+excluded.requests, bytes_total=bytes_total+excluded.bytes_total, "
                    "duration_sum=duration_sum+excluded.duration_sum, duration_count=duration_count+excluded.duration_count, "
                    "status_2xx=status_2xx+excluded.status_2xx, status_3xx=status_3xx+excluded.status_3xx, "
                    "status_4xx=status_4xx+excluded.status_4xx, status_5xx=status_5xx+excluded.status_5xx",
                    (domain, hour_ts, h['requests'], h['bytes_total'], h['duration_sum'], h['duration_count'], h['status_2xx'], h['status_3xx'], h['status_4xx'], h['status_5xx'])
                )
            for (day, ip) in dayips:
                cur.execute("INSERT OR IGNORE INTO daily_ips (domain,day,ip) VALUES (?,?,?)", (domain, day, ip))
            for (day, dim, value), c in dims.items():
                cur.execute(
                    "INSERT INTO daily_dim_counts (domain,day,dim,value,count) VALUES (?,?,?,?,?) "
                    "ON CONFLICT(domain,day,dim,value) DO UPDATE SET count=count+excluded.count",
                    (domain, day, dim, value, c)
                )
            for (day, bucket), c in buckets.items():
                cur.execute(
                    "INSERT INTO response_time_buckets (domain,day,bucket,count) VALUES (?,?,?,?) "
                    "ON CONFLICT(domain,day,bucket) DO UPDATE SET count=count+excluded.count",
                    (domain, day, bucket, c)
                )
            cur.executemany(
                "INSERT INTO request_log (domain,ts,client_ip,method,uri,status,size,duration,user_agent,referer) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                request_rows
            )
            cutoff = time.time() - self.__request_log_retention_days * 86400
            conn.execute("DELETE FROM request_log WHERE domain=? AND ts < ?", (domain, cutoff))

        conn.execute(
            "INSERT INTO log_offsets (domain,file_inode,byte_offset) VALUES (?,?,?) "
            "ON CONFLICT(domain) DO UPDATE SET file_inode=excluded.file_inode, byte_offset=excluded.byte_offset",
            (domain, st.st_ino, new_offset)
        )
        conn.commit()
        return processed

    def _collect_waf_events_to_db(self, conn):
        """Simpan event WAF (dari journalctl, jendela terbatas & bisa hilang saat journal
        di-vacuum systemd) secara permanen ke SQLite, dengan negara asal IP (GeoIP) di-attach.
        Dedup via unique_id (PRIMARY KEY) - aman dipanggil berulang, event lama tidak dobel."""
        events = self._get_waf_events(None)
        if not events:
            return 0
        country_cache = {}
        batch = []
        for e in events:
            uid = e.get("unique_id") or ""
            if not uid:
                continue
            ip = e.get("client_ip", "")
            if ip not in country_cache:
                country_cache[ip] = self._geoip_country(conn, ip)
            batch.append((
                uid, e.get("ts") or 0, e.get("domain", ""), ip, country_cache[ip],
                e.get("uri", ""), e.get("category", ""), e.get("rule_id", ""),
                e.get("message", ""), e.get("severity", ""), e.get("score", "")
            ))
        if not batch:
            return 0
        cur = conn.cursor()
        cur.executemany(
            "INSERT OR IGNORE INTO waf_events (unique_id,ts,domain,client_ip,country,uri,category,rule_id,message,severity,score) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            batch
        )
        conn.commit()
        return cur.rowcount

    def CollectStats(self, get):
        """Trigger koleksi statistik manual (tombol UI) untuk semua domain, plus simpan event WAF ke SQLite."""
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        cfg = self._get_config()
        domains = [s["domain"] for s in cfg.get("sites", [])]
        conn = self._stats_db()
        total = 0
        try:
            for d in domains:
                total += self._collect_stats_for_domain(conn, d)
            self._collect_waf_events_to_db(conn)
        finally:
            conn.close()
        return {"status": True, "msg": self._t("log_lines_processed", count=total), "processed": total}

    def CollectAllStats(self):
        """Dipanggil dari systemd timer frankenphp-statscollect - tanpa param get."""
        cfg = self._get_config()
        domains = [s["domain"] for s in cfg.get("sites", [])]
        conn = self._stats_db()
        try:
            for d in domains:
                self._collect_stats_for_domain(conn, d)
            self._collect_waf_events_to_db(conn)
        finally:
            conn.close()
        return True

    def _apply_stats_timer(self, interval_minutes):
        """Tulis ulang systemd timer frankenphp-statscollect dengan interval baru, reload, restart."""
        svc_dir = "/usr/lib/systemd/system" if os.path.isdir("/usr/lib/systemd/system") else "/lib/systemd/system"
        service_content = (
            "[Unit]\n"
            "Description=FrankenPHP Stats Collector\n"
            "After=frankenphp.service\n\n"
            "[Service]\n"
            "Type=oneshot\n"
            "User=root\n"
            "ExecStart=/www/server/panel/pyenv/bin/python3 %s/stats_collect.py\n"
        ) % self.__install_dir
        timer_content = (
            "[Unit]\n"
            "Description=Jalankan FrankenPHP Stats Collector periodik\n\n"
            "[Timer]\n"
            "OnBootSec=%smin\n"
            "OnUnitActiveSec=%smin\n\n"
            "[Install]\n"
            "WantedBy=timers.target\n"
        ) % (interval_minutes, interval_minutes)
        public.WriteFile(svc_dir + "/" + self.__stats_service + ".service", service_content)
        public.WriteFile(svc_dir + "/" + self.__stats_service + ".timer", timer_content)
        public.ExecShell("systemctl daemon-reload")
        public.ExecShell("systemctl enable --now %s.timer" % self.__stats_service)
        public.ExecShell("systemctl restart %s.timer" % self.__stats_service)

    @_locked
    def SetStatsInterval(self, get):
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        try:
            minutes = int(get.minutes) if ('minutes' in get and str(get.minutes).strip()) else 5
        except:
            return public.ReturnMsg(False, self._t("interval_must_be_number"))
        if minutes not in self.__stats_intervals:
            return public.ReturnMsg(False, self._t("interval_unknown", value=str(minutes)))
        cfg = self._get_config()
        cfg["stats_scan_minutes"] = minutes
        self._save_config(cfg)
        self._apply_stats_timer(minutes)
        result = self.GetServerStatus(get)
        result["msg"] = "Interval scan statistik diubah ke %s menit" % minutes
        result["status"] = True
        return result

    # ---- overview dashboard ----

    def GetSystemInfo(self, get):
        cpu = self._cpu_percent()

        mem_total = mem_avail = 0
        try:
            info = {}
            with open('/proc/meminfo') as f:
                for line in f:
                    parts = line.split(':')
                    if len(parts) == 2:
                        info[parts[0].strip()] = parts[1].strip()
            mem_total = int(info.get('MemTotal', '0 kB').split()[0])
            mem_avail = int(info.get('MemAvailable', '0 kB').split()[0])
        except:
            pass
        mem_used = max(mem_total - mem_avail, 0)
        mem_percent = round(mem_used / mem_total * 100, 1) if mem_total else 0

        disk_total = disk_used = disk_percent = 0
        try:
            st = os.statvfs(self.__install_dir)
            disk_total = st.f_blocks * st.f_frsize
            disk_free = st.f_bavail * st.f_frsize
            disk_used = disk_total - disk_free
            disk_percent = round(disk_used / disk_total * 100, 1) if disk_total else 0
        except:
            pass

        load1 = load5 = load15 = 0.0
        try:
            with open('/proc/loadavg') as f:
                parts = f.readline().split()
                load1, load5, load15 = float(parts[0]), float(parts[1]), float(parts[2])
        except:
            pass

        return {
            "status": True,
            "cpu_percent": cpu,
            "mem_total_kb": mem_total,
            "mem_used_kb": mem_used,
            "mem_percent": mem_percent,
            "disk_total_bytes": disk_total,
            "disk_used_bytes": disk_used,
            "disk_percent": disk_percent,
            "load1": load1,
            "load5": load5,
            "load15": load15,
        }

    def GetOverviewStats(self, get):
        """Agregat lintas domain untuk dashboard Ringkasan: total request 24 jam, request
        ternoda (malicious) 24 jam, trend per jam, top attacker IP, log intersepsi terbaru."""
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        cfg = self._get_config()
        sites = cfg.get("sites", [])
        domains = [s["domain"] for s in sites]

        now = time.time()
        since = now - 86400

        total_requests = 0
        trend_buckets = [0] * 24
        for d in domains:
            logfile = "%s/logs/access-%s.log" % (self.__install_dir, d)
            if not os.path.exists(logfile):
                continue
            shell = public.ExecShell("tail -n 20000 '%s'" % logfile)
            lines = (shell[0] or "").splitlines() if shell else []
            for line in lines:
                try:
                    obj = json.loads(line)
                except:
                    continue
                ts = obj.get("ts")
                if ts is None or ts < since:
                    continue
                total_requests += 1
                bucket = int((now - ts) // 3600)
                if 0 <= bucket < 24:
                    trend_buckets[23 - bucket] += 1

        events = self._get_waf_events(None)
        events_24h = [e for e in events if e.get("ts") and e["ts"] >= since]

        attacker_counts = {}
        for e in events_24h:
            ip = e.get("client_ip", "")
            if not ip:
                continue
            attacker_counts[ip] = attacker_counts.get(ip, 0) + 1
        top_attackers = sorted(attacker_counts.items(), key=lambda kv: -kv[1])[:10]
        top_attackers = [{"ip": ip, "count": c} for ip, c in top_attackers]

        recent = sorted(events_24h, key=lambda e: e.get("ts") or 0, reverse=True)[:50]

        return {
            "status": True,
            "domain_count": len(domains),
            "total_requests_24h": total_requests,
            "malicious_24h": len(events_24h),
            "trend": trend_buckets,
            "top_attackers": top_attackers,
            "recent_events": recent,
        }

    # ---- statistik website (query dari SQLite yang diisi collector) ----

    def GetWebStats(self, get):
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        domain = get.domain.strip() if ('domain' in get and get.domain.strip()) else "all"
        rng = get.range.strip() if ('range' in get and get.range.strip()) else "today"
        if rng not in ("today", "7d", "30d", "all"):
            rng = "today"

        conn = self._stats_db()
        try:
            now = time.time()
            today = time.strftime('%Y-%m-%d', time.gmtime(now))
            dom_filter = "" if domain == "all" else " AND domain=?"
            dom_args = [] if domain == "all" else [domain]

            if rng == "today":
                since_ts = int(now // 86400) * 86400
                rows = conn.execute(
                    "SELECT hour_ts, SUM(requests), SUM(bytes_total) FROM hourly_stats "
                    "WHERE hour_ts >= ?" + dom_filter + " GROUP BY hour_ts ORDER BY hour_ts",
                    [since_ts] + dom_args
                ).fetchall()
                trend = [{"label": time.strftime('%H:%M', time.gmtime(r[0])), "requests": r[1] or 0, "bytes": r[2] or 0} for r in rows]
                since_day = today
                agg_where = "hour_ts >= ?"
                agg_arg = since_ts
            else:
                days_back = {"7d": 6, "30d": 29, "all": 3650}[rng]
                since_day = time.strftime('%Y-%m-%d', time.gmtime(now - days_back * 86400))
                rows = conn.execute(
                    "SELECT strftime('%Y-%m-%d', hour_ts, 'unixepoch') AS d, SUM(requests), SUM(bytes_total) FROM hourly_stats "
                    "WHERE strftime('%Y-%m-%d', hour_ts, 'unixepoch') >= ?" + dom_filter + " GROUP BY d ORDER BY d",
                    [since_day] + dom_args
                ).fetchall()
                trend = [{"label": r[0], "requests": r[1] or 0, "bytes": r[2] or 0} for r in rows]
                agg_where = "strftime('%Y-%m-%d', hour_ts, 'unixepoch') >= ?"
                agg_arg = since_day

            agg = conn.execute(
                "SELECT SUM(requests), SUM(bytes_total), SUM(duration_sum), SUM(duration_count), "
                "SUM(status_2xx), SUM(status_3xx), SUM(status_4xx), SUM(status_5xx) FROM hourly_stats "
                "WHERE " + agg_where + dom_filter,
                [agg_arg] + dom_args
            ).fetchone()
            total_requests = agg[0] or 0
            total_bytes = agg[1] or 0
            dur_sum = agg[2] or 0
            dur_count = agg[3] or 0
            avg_duration = (dur_sum / dur_count) if dur_count else 0
            s2, s3, s4, s5 = (agg[4] or 0, agg[5] or 0, agg[6] or 0, agg[7] or 0)

            uip_row = conn.execute(
                "SELECT COUNT(DISTINCT ip) FROM daily_ips WHERE day >= ?" + dom_filter,
                [since_day] + dom_args
            ).fetchone()
            unique_ips = uip_row[0] or 0

            def top_dim(dim, limit=10):
                rows = conn.execute(
                    "SELECT value, SUM(count) c FROM daily_dim_counts WHERE day >= ? AND dim=?" + dom_filter +
                    " GROUP BY value ORDER BY c DESC LIMIT ?",
                    [since_day, dim] + dom_args + [limit]
                ).fetchall()
                return [{"value": r[0], "count": r[1]} for r in rows]

            bucket_order = ['<100ms', '100-300ms', '300ms-1s', '1-3s', '>3s']
            rows = conn.execute(
                "SELECT bucket, SUM(count) c FROM response_time_buckets WHERE day >= ?" + dom_filter + " GROUP BY bucket",
                [since_day] + dom_args
            ).fetchall()
            bucket_counts = {r[0]: r[1] for r in rows}
            total_bucketed = sum(bucket_counts.values())
            p95_bucket = None
            cum = 0
            for b in bucket_order:
                cum += bucket_counts.get(b, 0)
                if total_bucketed and cum / total_bucketed >= 0.95:
                    p95_bucket = b
                    break

            return {
                "status": True,
                "domain": domain,
                "range": rng,
                "total_requests": total_requests,
                "total_bytes": total_bytes,
                "avg_duration_ms": round(avg_duration * 1000, 1),
                "unique_ips": unique_ips,
                "status_2xx": s2, "status_3xx": s3, "status_4xx": s4, "status_5xx": s5,
                "error_rate_pct": round((s4 + s5) / total_requests * 100, 1) if total_requests else 0,
                "trend": trend,
                "top_uri": top_dim("uri"),
                "top_referrer": top_dim("referrer"),
                "method_breakdown": top_dim("method"),
                "protocol_breakdown": top_dim("protocol"),
                "tls_breakdown": top_dim("tls_version"),
                "ua_breakdown": top_dim("ua_category"),
                "response_time_buckets": [{"bucket": b, "count": bucket_counts.get(b, 0)} for b in bucket_order],
                "p95_bucket": p95_bucket,
            }
        finally:
            conn.close()

    def GetAttacksByCountry(self, get):
        """Agregat serangan (event WAF tersimpan) per negara asal IP (GeoIP), untuk peta
        serangan di Dashboard. Data DB-IP (CC BY 4.0) - lihat atribusi di frontend."""
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        domain = get.domain.strip() if ('domain' in get and get.domain.strip()) else "all"
        rng = get.range.strip() if ('range' in get and get.range.strip()) else "7d"
        if rng not in ("today", "7d", "30d", "all"):
            rng = "7d"

        conn = self._stats_db()
        try:
            now = time.time()
            if rng == "today":
                since = int(now // 86400) * 86400
            elif rng == "7d":
                since = now - 7 * 86400
            elif rng == "30d":
                since = now - 30 * 86400
            else:
                since = 0

            dom_filter = "" if domain == "all" else " AND domain=?"
            dom_args = [] if domain == "all" else [domain]

            rows = conn.execute(
                "SELECT country, COUNT(*) c FROM waf_events WHERE ts >= ?" + dom_filter + " AND country IS NOT NULL GROUP BY country ORDER BY c DESC",
                [since] + dom_args
            ).fetchall()
            total = sum(r[1] for r in rows)

            countries = []
            for country, count in rows:
                top_ip_row = conn.execute(
                    "SELECT client_ip, COUNT(*) c FROM waf_events WHERE ts >= ? AND country=?" + dom_filter + " GROUP BY client_ip ORDER BY c DESC LIMIT 1",
                    [since, country] + dom_args
                ).fetchone()
                countries.append({
                    "country": country,
                    "count": count,
                    "pct": round(count / total * 100, 1) if total else 0,
                    "top_ip": top_ip_row[0] if top_ip_row else None,
                    "top_ip_count": top_ip_row[1] if top_ip_row else 0,
                })

            unknown_row = conn.execute(
                "SELECT COUNT(*) FROM waf_events WHERE ts >= ?" + dom_filter + " AND country IS NULL",
                [since] + dom_args
            ).fetchone()
            unknown_count = unknown_row[0] or 0

            return {
                "status": True,
                "domain": domain,
                "range": rng,
                "total_attacks": total + unknown_count,
                "countries": countries,
                "unknown_count": unknown_count,
                # Tanpa ini frontend tidak bisa membedakan "tidak ada serangan" dari
                # "ada serangan tapi database GeoIP-nya belum terpasang", dan dua keadaan
                # itu terlihat sama persis: peta kosong.
                "geoip_loaded": self._geoip_loaded(conn),
            }
        finally:
            conn.close()

    def GetRequestLog(self, get):
        """Daftar request mentah (drill-down dari tabel Status Code di tab Statistik).
        Sumber tabel request_log - retensi 30 hari (lihat __request_log_retention_days),
        beda dari data agregat lain yang tak terbatas."""
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        domain = get.domain.strip() if ('domain' in get and get.domain.strip()) else "all"
        rng = get.range.strip() if ('range' in get and get.range.strip()) else "today"
        if rng not in ("today", "7d", "30d", "all"):
            rng = "today"
        status_filter = get.status_filter.strip() if ('status_filter' in get and get.status_filter.strip()) else "all"
        if status_filter not in ("2xx", "3xx", "4xx", "5xx", "all"):
            status_filter = "all"
        try:
            offset = max(0, int(get.offset)) if ('offset' in get and str(get.offset).strip()) else 0
        except:
            offset = 0
        limit = 50

        conn = self._stats_db()
        try:
            now = time.time()
            if rng == "today":
                since = int(now // 86400) * 86400
            elif rng == "7d":
                since = now - 7 * 86400
            elif rng == "30d":
                since = now - 30 * 86400
            else:
                since = 0

            where = ["ts >= ?"]
            args = [since]
            if domain != "all":
                where.append("domain=?")
                args.append(domain)
            if status_filter != "all":
                lo = {"2xx": 200, "3xx": 300, "4xx": 400, "5xx": 500}[status_filter]
                where.append("status >= ? AND status < ?")
                args.extend([lo, lo + 100])
            where_sql = " AND ".join(where)

            total = conn.execute("SELECT COUNT(*) FROM request_log WHERE " + where_sql, args).fetchone()[0]
            rows = conn.execute(
                "SELECT domain, ts, client_ip, method, uri, status, size, duration FROM request_log WHERE " + where_sql +
                " ORDER BY ts DESC LIMIT ? OFFSET ?",
                args + [limit, offset]
            ).fetchall()

            requests = [{
                "domain": r[0], "ts": r[1], "client_ip": r[2], "method": r[3], "uri": r[4],
                "status": r[5], "size": r[6], "duration_ms": round((r[7] or 0) * 1000, 1),
            } for r in rows]

            return {
                "status": True,
                "domain": domain,
                "range": rng,
                "status_filter": status_filter,
                "total": total,
                "offset": offset,
                "limit": limit,
                "requests": requests,
            }
        finally:
            conn.close()

    # ---- config PHP runtime FrankenPHP (php.ini di install_dir - PHP embedded, BUKAN PHP CLI aapanel) ----

    __php_ini_file = __install_dir + "/php.ini"
    __php_config_keys = ("memory_limit", "upload_max_filesize", "post_max_size", "max_execution_time", "max_input_time", "date.timezone", "display_errors")

    def _php_runtime_ini_get(self, keys):
        """Query nilai ini directive yg AKTIF di PHP embedded FrankenPHP (gabungan default bawaan +
        override php.ini), pakai binary asli via subcommand 'php-cli' - lebih akurat drpd parsing
        teks php.ini sendiri (yg mungkin tidak menyebut directive kalau masih default)."""
        expr = ".'|'.".join("ini_get('%s')" % k for k in keys)
        shell = public.ExecShell(
            "HOME=%s XDG_DATA_HOME=%s/.local/share XDG_CONFIG_HOME=%s/.config PHPRC=%s %s php-cli -r \"echo %s;\"" % (
                self.__install_dir + "/home", self.__install_dir + "/home", self.__install_dir + "/home",
                self.__install_dir, self.__bin, expr
            )
        )
        out = (shell[0] or "").strip() if shell else ""
        parts = out.split("|")
        if len(parts) != len(keys):
            return {}
        return dict(zip(keys, parts))

    def GetPhpConfig(self, get):
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))
        values = self._php_runtime_ini_get(self.__php_config_keys)
        if not values:
            return public.ReturnMsg(False, self._t("php_config_read_failed"))
        return {"status": True, "config": values}

    def SetPhpConfig(self, get):
        """Update php.ini runtime FrankenPHP (bukan PHP CLI aapanel - itu instalasi terpisah, tidak
        dikelola plugin ini). Restart service supaya PHP embedded baca ulang php.ini (tidak ada
        hot-reload utk ini directive semacam ini)."""
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))

        def get_val(key):
            return get[key].strip() if (key in get and get[key].strip()) else None

        updates = {}

        mem = get_val('memory_limit')
        if mem is not None:
            if not re.match(r'^-1$|^\d+[KMG]?$', mem, re.I):
                return public.ReturnMsg(False, self._t("memory_limit_invalid"))
            updates['memory_limit'] = mem

        for key in ('upload_max_filesize', 'post_max_size'):
            val = get_val(key)
            if val is not None:
                if not re.match(r'^\d+[KMG]?$', val, re.I):
                    return public.ReturnMsg(False, self._t("size_value_invalid", key=key))
                updates[key] = val

        for key in ('max_execution_time', 'max_input_time'):
            val = get_val(key)
            if val is not None:
                try:
                    n = int(val)
                except:
                    return public.ReturnMsg(False, self._t("seconds_value_invalid", key=key))
                if n < -1 or n > 86400:
                    return public.ReturnMsg(False, self._t("seconds_range_invalid", key=key))
                updates[key] = str(n)

        tz = get_val('date.timezone')
        if tz is not None:
            if not re.match(r'^[A-Za-z_]+(/[A-Za-z_-]+)*$', tz):
                return public.ReturnMsg(False, self._t("timezone_invalid"))
            updates['date.timezone'] = tz

        disp = get_val('display_errors')
        if disp is not None:
            if disp not in ('On', 'Off'):
                return public.ReturnMsg(False, self._t("display_errors_invalid"))
            updates['display_errors'] = disp

        if not updates:
            return public.ReturnMsg(False, self._t("no_changes_submitted"))

        content = public.ReadFile(self.__php_ini_file) or ""
        lines = content.splitlines()
        seen = set()
        new_lines = []
        for line in lines:
            m = re.match(r'^\s*([A-Za-z_.]+)\s*=', line)
            if m and m.group(1) in updates:
                key = m.group(1)
                new_lines.append("%s = %s" % (key, updates[key]))
                seen.add(key)
            else:
                new_lines.append(line)
        for key, val in updates.items():
            if key not in seen:
                new_lines.append("%s = %s" % (key, val))
        public.WriteFile(self.__php_ini_file, "\n".join(new_lines) + "\n")

        public.ExecShell("systemctl restart %s" % self.__service)
        time.sleep(1)

        result = self.GetServerStatus(get)
        result["msg"] = self._t("php_config_saved_restarted")
        result["status"] = True
        return result

    # ---- wrapper CLI global utk PHP embedded FrankenPHP (dipakai artisan/composer dst,
    # extension jauh lebih lengkap drpd PHP CLI aapanel - lihat GetPhpConfig) ----

    __php_cli_wrapper_script = __install_dir + "/bin/php-cli-wrapper.sh"
    __php_cli_wrapper_link = "/usr/bin/php"

    def GetPhpCliWrapperStatus(self, get):
        installed = False
        if os.path.islink(self.__php_cli_wrapper_link):
            try:
                installed = os.readlink(self.__php_cli_wrapper_link) == self.__php_cli_wrapper_script
            except:
                installed = False
        return {"status": True, "installed": installed, "path": self.__php_cli_wrapper_link}

    def _php_cli_wrapper_script_body(self):
        """Isi skrip wrapper `php`. Dipisah dari SetupPhpCliWrapper supaya isinya bisa
        dibaca sebagai skrip bash utuh, bukan sebagai potongan string yang disambung."""
        return WRAPPER_PHP_CLI.replace("__DIR__", self.__install_dir).replace("__BIN__", self.__bin)

    def SetupPhpCliWrapper(self, get):
        """Arahkan command 'php' sistem (/usr/bin/php) ke PHP EMBEDDED FrankenPHP (extension jauh
        lebih lengkap drpd PHP CLI aapanel bawaan panel: ada pdo_pgsql, redis, intl, bcmath,
        sodium, dll). PERHATIAN: ini mengganti symlink php SISTEM (dipakai composer/artisan/script
        apa pun yang manggil "php") - kalau ada instalasi PHP lain (mis. PHP CLI aapanel) yang
        justru dibutuhkan sbg "php" default, jangan aktifkan ini atau kembalikan manual via
        `ln -sf /path/php/asli /usr/bin/php`."""
        if not self._is_installed():
            return public.ReturnMsg(False, self._t("not_installed"))

        script = self._php_cli_wrapper_script_body()
        public.WriteFile(self.__php_cli_wrapper_script, script)
        public.ExecShell("chmod +x '%s'" % self.__php_cli_wrapper_script)
        public.ExecShell("ln -sf '%s' '%s'" % (self.__php_cli_wrapper_script, self.__php_cli_wrapper_link))

        # Divalidasi lewat `-v`, justru karena flag itulah yang dulu gagal: subcommand
        # "php-cli" FrankenPHP hanya mengenal `<script>` dan `-r <kode>`, dan wrapper inilah
        # yang menerjemahkan sisanya. Menguji dengan `-r` berarti menguji FrankenPHP, bukan
        # terjemahannya - lulus sekalipun `php -v` tetap rusak di tangan pemakai.
        shell = public.ExecShell("%s -v" % self.__php_cli_wrapper_link)
        out = (shell[0] or "").strip() if shell else ""
        if "PHP" not in out:
            return public.ReturnMsg(False, self._t("wrapper_created_but_failed", detail=(shell[1] or out)))

        return {
            "status": True,
            "msg": self._t("php_cli_wrapper_active"),
            "path": self.__php_cli_wrapper_link,
            "version_output": out,
        }
