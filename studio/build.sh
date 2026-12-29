#!/usr/bin/env bash
# Compiles the CharaStudio plugins against your own copy of the game.
#   ./build.sh GAME_FOLDER [OUTPUT_FOLDER]      the DLLs go to OUTPUT_FOLDER (default: build/ next to this file)
# It uses Mono's compiler (mcs) or, without it, the one that Wine brings.
set -euo pipefail

game=$(realpath -- "${1:?Use: ./build.sh GAME_FOLDER [OUTPUT_FOLDER]}")
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
mkdir -p -- "${2:-$here/build}"
out=$(realpath -- "${2:-$here/build}")
studio="$game/CharaStudio_Data/Managed" main="$game/Koikatu_Data/Managed" core="$game/BepInEx/core" plugins="$game/BepInEx/plugins"
[[ -f "$studio/Assembly-CSharp.dll" ]] || { echo "$game does not look like a Koikatsu folder with CharaStudio." >&2; exit 1; }

if command -v mcs > /dev/null; then
    compile() { mcs "$@"; }
    path() { printf '%s' "$1"; }
else
    wine_mono="${WINEPREFIX:-$HOME/.wine}/drive_c/windows/mono/mono-2.0/lib/mono/4.5/mcs.exe"
    [[ -f "$wine_mono" ]] || { echo "Install Mono (mcs), or Wine with its Mono." >&2; exit 1; }
    compile() { WINEDEBUG=-all wine "$wine_mono" "$@"; }
    path() { printf 'Z:%s' "${1//\//\\}"; }
fi

build() {   # name of the DLL, folder of the source, references...
    local dll="$out/$1.dll" arguments=() file; local source="$here/$2"; shift 2
    for file in "$@" "$core/BepInEx.dll" "$core/0Harmony.dll"; do
        [[ -f "$file" ]] || { echo "Missing $file" >&2; return 1; }
        arguments+=("-r:$(path "$file")")
    done
    for file in "$source"/*.cs "$source"/KKBridge/*.cs; do [[ -f "$file" ]] && arguments+=("$(path "$file")"); done
    [[ -d "$source/KKBridge" ]] && arguments+=("-resource:$(path "$source/KKBridge/config.json"),KKBridge.Config.config.json" "-resource:$(path "$source/KKBridge/Icon.png"),KKBridge.Resources.Icon.png")
    for file in "$source"/*.tsv; do [[ -f "$file" ]] && arguments+=("-resource:$(path "$file"),KKBP.$(basename "$file" .tsv)"); done
    rm -f -- "$dll"
    compile -nologo -sdk:2 -target:library -r:System.Core -r:System.Xml "-out:$(path "$dll")" "${arguments[@]}" 2>&1 | grep -E 'error|warning CS' || true
    [[ -s "$dll" ]] || { echo "$dll was not made." >&2; return 1; }
    echo "$dll"
}

unity=("$studio/UnityEngine.dll" "$studio/UnityEngine.UI.dll" "$studio/Assembly-CSharp.dll" "$studio/Assembly-CSharp-firstpass.dll")
build KKBP.StudioMotion motion "${unity[@]}" &
build KKBP.StudioPoses poses "${unity[@]}" &
build KKBP.CarasCompletas full-faces "${unity[@]}" &
build KKBP.ReemplazoParcial partial-replace "${unity[@]}" "$plugins/KK_BepisPlugins/ExtensibleSaveFormat.dll" &
build KKBridge bridge "${unity[@]}" &
build KKBP.StudioExport export "$main/UnityEngine.dll" "$main/UnityEngine.UI.dll" "$main/Assembly-CSharp.dll" "$main/Assembly-CSharp-firstpass.dll" \
    "$plugins/KKAPI.dll" "$plugins/KKBP_Exporter.dll" &
failed=0
for job in $(jobs -p); do wait "$job" || failed=1; done
exit $failed
