#!/usr/bin/env bash
set -euo pipefail
umask 077

input="$(cat)"
cache_dir="${XDG_CACHE_HOME:-$HOME/.cache}/opencode"
cache_file="$cache_dir/agy-quota.json"

if [[ -n "$input" ]] && command -v jq >/dev/null 2>&1; then
  mkdir -p "$cache_dir"
  if filtered="$(printf '%s' "$input" | jq -ce \
    'select(.quota | type == "object" and length > 0)
     | {plan_tier, quota: (.quota | with_entries(
         .value |= {remaining_fraction, remaining_amount, reset_time, reset_in_seconds, disabled}
       ))}' 2>/dev/null)"; then
    tmp_file="$(mktemp "$cache_dir/agy-quota.json.tmp.XXXXXXXX")"
    if printf '%s\n' "$filtered" > "$tmp_file"; then
      mv -f "$tmp_file" "$cache_file" || rm -f "$tmp_file"
    else
      rm -f "$tmp_file"
    fi
  fi
fi

orig="${AGY_ORIG_STATUSLINE:-$HOME/.gemini/antigravity-cli/statusline.sh}"
if [[ -x "$orig" && "$orig" != "$0" ]]; then
  printf '%s\n' "$input" | "$orig"
fi
