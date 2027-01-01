# =============================================================================
# idf_env.sh — Charge l'environnement ESP-IDF (À SOURCER, ne pas exécuter)
# =============================================================================
# Usage : . tools/idf_env.sh   (depuis un script bash)
#
# Si IDF_PATH est déjà défini, ne fait rien. Sinon, dans l'ordre :
#   1. Installation EIM (~/.espressif/tools/eim_idf.json) : charge les variables
#      via le mode non interactif "-e" du script d'activation. Le script EIM
#      refuse d'être sourcé directement depuis un script (garde-fou
#      is_sourced), d'où ce détour.
#   2. Installation classique (~/esp/esp-idf/export.sh).
#
# Définit aussi la fonction shell idf.py() si elle n'existe pas déjà (le script
# d'activation EIM ne la définit que pour les shells interactifs).
# =============================================================================

if [ -z "$IDF_PATH" ]; then
    _IDF_ENV_JSON="$HOME/.espressif/tools/eim_idf.json"
    if [ -f "$_IDF_ENV_JSON" ]; then
        _IDF_ACTIVATE=$(python3 -c "
import json
try:
    with open('$_IDF_ENV_JSON') as f:
        data = json.load(f)
    insts = data.get('idfInstalled', [])
    selected = data.get('idfSelectedId')
    script = next((i.get('activationScript') for i in insts if i.get('id') == selected), None)
    if not script and insts:
        script = insts[0].get('activationScript')
    print(script or '')
except Exception:
    print('')
")
        if [ -n "$_IDF_ACTIVATE" ] && [ -f "$_IDF_ACTIVATE" ]; then
            _IDF_ENV=$("$_IDF_ACTIVATE" -e)
            _IDF_PATH_ADD=""
            while IFS= read -r line; do
                case "$line" in
                    PATH=*)        _IDF_PATH_ADD="${line#PATH=}" ;;
                    SYSTEM_PATH=*) ;;
                    *=*)           export "$line" ;;
                esac
            done <<< "$_IDF_ENV"
            [ -n "$_IDF_PATH_ADD" ] && export PATH="$_IDF_PATH_ADD:$PATH"
            unset _IDF_ENV _IDF_PATH_ADD
        fi
        unset _IDF_ACTIVATE
    fi
    unset _IDF_ENV_JSON

    # Installation classique de ESP-IDF (~/esp/esp-idf)
    if [ -z "$IDF_PATH" ] && [ -f "$HOME/esp/esp-idf/export.sh" ]; then
        . "$HOME/esp/esp-idf/export.sh"
    fi
fi

# Rendre idf.py utilisable dans les scripts non interactifs
if [ -n "$IDF_PATH" ] && ! command -v idf.py >/dev/null 2>&1; then
    if [ -n "$IDF_PYTHON_ENV_PATH" ] && [ -x "$IDF_PYTHON_ENV_PATH/bin/python" ]; then
        idf.py() { "$IDF_PYTHON_ENV_PATH/bin/python" "$IDF_PATH/tools/idf.py" "$@"; }
    else
        idf.py() { python3 "$IDF_PATH/tools/idf.py" "$@"; }
    fi
fi
