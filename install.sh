#!/usr/bin/env bash
set -euo pipefail
umask 077

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
backup="$HOME/.agent-config-backups/$(date +%Y%m%d-%H%M%S)-$$"

link_config() {
    local src="$1" dest="$HOME/$2" saved="$backup/$2"
    mkdir -p -- "$(dirname -- "$dest")"
    if [[ -L "$dest" && "$(readlink -- "$dest")" == "$src" ]]; then
        printf 'Already linked: %s\n' "$dest"
        return
    fi
    if [[ -e "$dest" && ! -L "$dest" ]]; then
        mkdir -p -- "$(dirname -- "$saved")"
        mv -T -- "$dest" "$saved"
        printf 'Backup: %s\n' "$saved"
    fi
    if ! ln -sfnT -- "$src" "$dest"; then
        if [[ -e "$saved" ]]; then mv -T -- "$saved" "$dest"; fi
        return 1
    fi
    printf 'Installed: %s\n' "$dest"
}

for rel in skills opencode/plugins opencode/opencode.jsonc opencode/cli.json; do
    [[ -e "$root/$rel" ]] || { echo "Missing: $rel" >&2; exit 1; }
done
command -v bun >/dev/null || { echo "Install Bun first." >&2; exit 1; }
for dir in "$root"/opencode/plugins/*; do
    [[ -f "$dir/package.json" && "${dir##*/}" != node_modules ]] || continue
    printf 'bun install: %s\n' "${dir##*/}"
    (cd -- "$dir" && bun install)
done

link_config "$root/skills" .config/opencode/skills
link_config "$root/skills" .gemini/config/skills
link_config "$root/opencode/plugins" .config/opencode/plugins
for file in opencode.jsonc cli.json; do
    link_config "$root/opencode/$file" ".config/opencode/$file"
done

list="$root/agy/plugins.txt"
if command -v agy >/dev/null && [[ -s "$list" ]]; then
    mapfile -t targets < <(sed -E 's/#.*//; s/^[[:space:]]+//; s/[[:space:]]+$//; /^$/d' "$list")
    if ((${#targets[@]})); then
        installed=$(agy plugin list --json | bun -e '
            const data = await Bun.stdin.json();
            for (const item of data.plugins ?? data) {
                const name = typeof item === "string" ? item : item.name ?? item.id;
                if (!name) throw Error("Unknown agy plugin entry");
                console.log(name.split("@")[0]);
            }')
        for target in "${targets[@]}"; do
            [[ $target =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]*(@[A-Za-z0-9_][A-Za-z0-9_.-]*)?$ ]] ||
                { echo "Invalid agy plugin name: $target" >&2; exit 1; }
            name=${target%%@*}
            if ! grep -Fxq -- "$name" <<< "$installed"; then
                agy plugin install "$target"
                installed+=$'\n'"$name"
            fi
        done
    fi
fi
