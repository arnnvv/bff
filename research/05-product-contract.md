# bff product contract: what it must do to replace fzf

Checked 2026-12-30/31 against:

- fzf source at `ref/fzf` (f344eab, 0.77.0) and the installed Homebrew fzf 0.77.0
- fzf.vim fe5f1fd (2026-11-15), fzf-lua 14d424a (2026-12-29), fzf-tab 24105b1 (2026-06-04), shallow clones from GitHub
- The fzf issue tracker through `gh` (270 open and 3,002 closed issues)

Marks used below: **[ran]** means I ran fzf 0.77.0 and saw it. **[src]** means I read it in source. **[judgement]** means it is my call.

## 0. Conclusions

1. **An alias is not enough.** The Ctrl-R/Ctrl-T/Alt-C widgets call `$(__fzfcmd)`, and a command name that comes out of a substitution is not alias-expanded, in zsh or bash [ran]. fzf.vim looks for an executable called `fzf`. bff needs either a `fzf` link earlier on `PATH`, or its own `bff --zsh` / `bff --bash` scripts.
2. **The version string is part of the contract.** fzf.vim refuses anything below 0.63.0. fzf-lua turns features on by version, up to 0.73. `bff --version` has to start with an fzf-compatible number, for example `0.77.0 (bff 0.1.0)`.
3. **One unknown flag kills the whole picker.** fzf exits 2 on any unknown option or action [ran], including one in `FZF_DEFAULT_OPTS`. bff should parse the full 0.77 grammar from the first release, even where the feature is not built yet.
4. **The T0 set is bigger than it looks.** The plugins need `reload`, `transform`, `execute-silent`, `print`, `rebind` and `change-preview-window`. An fzf without the event and action engine is not a replacement.
5. **Structured input should not be the headline.** Demand on the tracker is close to nil. Build the record model underneath, and ship the part people ask for: search one set of columns while showing another.
6. **fzf can accept an item that does not match the query.** If the query and Enter arrive together, `seq 5 | fzf` given `3⏎` returns `1` [ran]. This is a correctness win for bff that costs nothing in compatibility.

## 1. Evidence: what each integration passes

### 1.1 Bundled shell scripts [src]

| Caller | Flags | Actions, events, placeholders, env |
|---|---|---|
| All widgets (`__fzf_defaults`) | `--height 40% --min-height 20+ --bind=ctrl-z:ignore` | reads `FZF_DEFAULT_OPTS_FILE` itself, then sets it empty |
| Ctrl-T, bash/zsh | `--reverse --walker=file,dir,follow,hidden --scheme=path -m` | `FZF_DEFAULT_COMMAND` set from `FZF_CTRL_T_COMMAND`; stdin is `/dev/tty` |
| Alt-C, bash/zsh | `--reverse --walker=dir,follow,hidden --scheme=path +m` | same pattern |
| Ctrl-R, zsh | `-n2..,.. --scheme=history --bind=ctrl-r:toggle-sort,alt-r:toggle-raw --wrap-sign '\t↳ ' --highlight-line --multi --query=… --read0` | multi-line items; `--read0` only when perl is present |
| Ctrl-R, bash 4+ | the same, plus two `--bind` options | `shift-delete:execute-silent(cat {+f1} >> F)+exclude-multi`, `ctrl-z:transform(… echo restore-excluded)` |
| Ctrl-R, fish | `--nth=2..,.. --scheme=history --multi --no-multi-line --no-wrap --wrap-sign --preview-wrap-sign --freeze-left=1 --accept-nth=3.. --delimiter='\t' --ansi --read0 --print0 --with-shell --tabstop --with-nth --preview --preview-window=right,50%,wrap-word,follow,info,hidden` | `transform-with-nth`, `change-with-nth`, `bg-transform`, `exclude-multi`, `restore-excluded`, `toggle-raw`; events `start`, `resize`, `focus`, `multi`; `{+sf3..}`; `FZF_CURRENT_ITEM`, `FZF_COLUMNS`, `FZF_SELECT_COUNT`, `FZF_WRAP` |
| Ctrl-T / Alt-C, fish | `--print0 --walker-root=DIR --query=` plus the shared set | |
| `**<TAB>` paths | `--reverse --scheme=path -q X --walker W --walker-root=D` | |
| `kill **<TAB>` | `-m --header-lines=1 --no-preview --wrap --color fg:dim,nth:regular` | `click-header:transform:…` returning `change-nth()+change-prompt()`; `FZF_KEY`, `FZF_NTH`, `FZF_CLICK_HEADER_NTH`, `FZF_CLICK_HEADER_WORD` |
| `fzf-tmux` | `--no-height --bind=ctrl-z: --no-tmux`, plus `--margin 0,1` or `--border` | |
| Nushell | the shared set, plus `+m`, `--read0`, `--print0` | |

Shell-side variables, read by the scripts and not by the binary: `FZF_CTRL_T_COMMAND/OPTS`, `FZF_CTRL_R_COMMAND/OPTS`, `FZF_CTRL_R_TIMEFORMAT` (fish), `FZF_ALT_C_COMMAND/OPTS`, `FZF_COMPLETION_TRIGGER/OPTS/PATH_OPTS/DIR_OPTS`, `FZF_COMPLETION_PATH_COMMANDS/DIR_COMMANDS/VAR_COMMANDS`, `FZF_TMUX`, `FZF_TMUX_HEIGHT`, `FZF_TMUX_OPTS`. Reusing fzf's MIT-licensed scripts, with the notice kept, gives all of these for free.

### 1.2 Vim base plugin and fzf.vim [src]

- **Discovery:** `executable('fzf')`, then `fzf --version --no-height`. Minimum version is 0.53.0 for the base plugin and **0.63.0** for fzf.vim.
- **Added to every call:** `--no-height` (terminal window) or `--no-tmux --height=N`, plus `--border STYLE`, `--margin 0,1`, `--color=…`, `--history FILE`, `--expect=ctrl-t,ctrl-x,ctrl-v`, `--force-tty-in` (tmux without a source).
- **Pickers pass:** `--ansi --multi -m +m -x --extended --prompt --query -q --nth -n --with-nth --delimiter -d --tiebreak=index|begin --tabstop --header-lines --scheme --read0 --sync --tac --cycle --scroll-off --gap --highlight-line --layout=reverse-list --disabled --expect --no-expect --preview --preview-window '+{2}/2' --no-unicode --no-hscroll --algo=v1 --footer --list-border --header-border inline --info inline-right --no-separator --no-padding --no-margin`.
- **Not gated by version:** `:Commands`, `:Changes`, `:Marks` and `:Windows` pass `--list-border --header-border inline --info inline-right --no-separator` unconditionally. They exit 2 if bff cannot parse those.
- **Actions:** `toggle-preview`, `select-all`, `deselect-all`, `toggle-sort`, `reload`, `execute-silent`, `exclude`, `pos`, `offset-middle`. **Events:** `start`, `change`, `focus`. **Placeholders:** `{}`, `{q}`, `{2}`, `{-1}`, `{3..}`.
- **Output:** line 1 is the `--expect` key (empty for Enter), then the items. Exit code 2 raises an error; 0, 1 and 130 do not.

### 1.3 fzf-lua [src]

- **Discovery:** `fzf_bin` can point at any path, so `fzf_bin = 'bff'` works. A basename starting with `sk` switches it to skim behaviour; anything else is treated as fzf. Minimum version 0.36.
- **Always passed:** `--ansi --info=inline-right --height=100% --layout=reverse --border=none --highlight-line --print-query --preview-window=nohidden:right:0 --bind --color`.
- **Per picker:** `--multi --no-multi --delimiter --nth --with-nth --tiebreak --tabstop --header-lines --header --scheme --history --query --prompt --disabled --read0 --print0 --gap --wrap --preview`. The older colon-separated `--preview-window` syntax is what it uses.
- **Delimiters are regular expressions:** `[\t]`, `[:]`, `[│]`, `[\t\)]`.
- **Actions:** `print(k)+accept` (its replacement for `--expect`), `abort`, `reload`, `transform`, `execute-silent`, `unbind`, `rebind`, `change-preview-window`, `pos`, `search`, `toggle-all`, `select-all`, `first`, `last`, `half-page-up/down`, `beginning-of-line`, `end-of-line`, `unix-line-discard`, `toggle-preview`, `toggle-preview-wrap`, `preview-up/down`, `preview-page-up/down`.
- **Events:** `start`, `load`, `change`, `zero`, `resize`, with `:+action` append syntax and `start,change:+…` lists.
- **Version switches:** 0.40 `zero`; 0.45 `transform`; 0.46 `resize`; 0.53 `print`, `--tmux`, multiline; 0.59 `search`; 0.69 `change-with-nth`; 0.73 `every(2)`. Claiming 0.77 commits bff to all of them.

### 1.4 fzf-tab [src]

- **Flags:** `--ansi --bind --cycle --delimiter='\x00' --expect=/,alt-enter, --header-lines --height=N --layout=reverse --multi --nth=2,3 --print-query --query --tiebreak=begin [--preview]`. The trailing comma in `--expect` must be accepted, and is [ran].
- **Actions:** `down`, `up`, `top`, `toggle`, `backward-delete-char/eof`, `reload`. Key names arrive as `F1`/`F2`, so key parsing must ignore case.
- **Items contain NUL bytes** as field separators, on newline-delimited input. Items cannot be C strings.
- **Output order:** query, key, items. A single line means "query typed, nothing matched".
- It clears `FZF_DEFAULT_OPTS` unless told otherwise and sets `SHELL=zsh`, so child commands must run through `$SHELL -c`.

### 1.5 What people put in their dotfiles

GitHub code search for `FZF_DEFAULT_OPTS` plus each flag. Counts are approximate, cover forks, and match loosely (`--border` also catches `--border-label`). Use them for ranking only.

| Flag | Files | Flag | Files | Flag | Files |
|---|---|---|---|---|---|
| (any) | 50,944 | `--reverse` | 10,368 | `--inline-info` | 3,012 |
| `--color` | 35,712 | `--ansi` | 8,696 | `--with-nth` | 2,928 |
| `--height` | 23,040 | `--prompt` | 7,776 | `--cycle` | 2,880 |
| `--preview` | 18,624 | `--style` | 7,200 | `--margin` | 2,536 |
| `--bind` | 15,328 | `--multi` | 6,496 | `--exact` | 2,180 |
| `--layout` | 14,944 | `--info` | 5,968 | `--history` | 1,574 |
| `--border` | 14,160 | `--pointer` | 3,616 | `--tmux` | 1,526 |
| `--preview-window` | 10,880 | `--marker` | 3,408 | `--padding` | 1,420 |
| | | `--tiebreak` | 3,460 | `--scrollbar`, `--separator`, `--no-mouse` | ~1,050 each |

`--color`, `--border`, `--preview` and `--bind` are therefore T0 on usage as well as on plugin evidence.

## 2. Inventory and tiers

- **T0**: breaks ordinary users, the shell widgets or a named plugin. **T0f**: needed only by fish's bundled Ctrl-R.
- **T1**: common. **T2**: long tail. **Skip**: with a reason.
- Every T1 and T2 item must still *parse* in the first release (section 6.2).
- `--no-X` and `+x` forms carry the tier of `X`.

### 2.1 Options

| Group | T0 | T1 | T2 | Skip |
|---|---|---|---|---|
| Search | `-x --extended`, `-e --exact`, `-i --ignore-case`, `+i`, `--smart-case`, `--scheme`, `-n --nth`, `--with-nth`, `-d --delimiter`, `-s --sort`, `+s --no-sort`, `--tiebreak`, `--disabled` (`--phony`, `--enabled`), `--algo` (accept the value) | `--accept-nth` (T0f), `--literal` | `--tail`, `--extended-exact` | |
| Input/output | `--read0`, `--print0`, `--ansi`, `--sync` (`--async`) | | `--no-tty-default`, `--tty-default` | |
| Style | `--color`, `--no-color` | `--style`, `--no-bold` (`--bold`) | `--black`, `--no-256` (`+2`), `--ambidouble` | |
| Display | `--height` (including `~` and negative), `--min-height` (including `+`), `--no-height`, `--no-tmux`/`--no-popup`, `--force-tty-in` | `--tmux`/`--popup`, `--no-clear` (`--clear`) | | |
| Layout | `--layout`, `--reverse`, `--border`, `--margin`, `--padding` | `--border-label`, `--border-label-pos` | | |
| List | `-m --multi[=N]`, `--cycle`, `--highlight-line`, `--wrap`, `--wrap-sign`, `--tac`, `--gap`, `--scroll-off`, `--no-hscroll` (`--hscroll`), `--tabstop`, `--list-border`, `--multi-line` | `--pointer`, `--marker`, `--ellipsis`, `--scrollbar`, `--track`, `--keep-right`, `--gutter`, `--hscroll-off`, `--no-multi-line` (T0f), `--freeze-left` (T0f), `--id-nth`, `--wrap-word`, `--raw` | `--freeze-right`, `--gap-line`, `--marker-multi-line`, `--gutter-raw`, `--jump-labels`, `--list-label`, `--list-label-pos` | |
| Input section | `--prompt`, `--info` (all styles), `--inline-info`, `--no-info`, `--no-separator`, `--separator` | `--ghost`, `--filepath-word`, `--info-command`, `--input-border`, `--no-input` | `--spinner`, `--input-label`, `--input-label-pos` | |
| Preview | `--preview`, `--no-preview`, `--preview-window` (comma and colon syntax, `+{2}/2` offset, `~N`, `hidden`, `<N(…)`), `--preview-border` | `--preview-label`, `--preview-label-pos`, `--preview-wrap-sign` (T0f) | `--preview2`, `--preview2-window`, `--preview2-border`, `--preview2-label`, `--preview2-label-pos`, `--preview2-wrap-sign` (new in 0.77) | |
| Header/footer | `--header`, `--header-lines`, `--header-border` (including `inline`), `--footer` | `--header-first`, `--header-lines-border`, `--footer-border` | `--header-label`, `--header-label-pos`, `--footer-label`, `--footer-label-pos` | |
| Scripting | `-q --query`, `-1 --select-1`, `-0 --exit-0`, `-f --filter`, `--print-query`, `--expect`, `--no-expect` | | | |
| Bindings | `--bind` | | `--toggle-sort=KEY` (old form of `--bind KEY:toggle-sort`) | |
| Walker | `--walker`, `--walker-root`, `--walker-skip` | | | |
| History | `--history`, `--history-size` | | | |
| Shell | `--bash`, `--zsh` | `--fish` | `--nushell` | |
| Advanced | `--unicode`/`--no-unicode` | `--with-shell` (T0f), `--listen`, `--no-mouse` | `--listen-unsafe`, `--threads` | `--bench`, `--profile-cpu`, `--profile-mem`, `--profile-block`, `--profile-mutex`: fzf developer tools. `--no-winpty`, `--proxy-script`: Windows and internal re-exec plumbing |
| Help | `--version`, `-h --help` | `--man` | | |

Option values that must parse too:

- **Border styles:** `rounded`, `sharp`, `bold`, `block`, `thinblock`, `double`, `dashed`, `horizontal`, `vertical`, `top`/`up`, `bottom`/`down`, `left`, `right`, `line`, `none`, and `inline` for header and footer.
- **Preview window:** position, size, `border-STYLE`, `noborder`, and `wrap`, `wrap-word`, `cycle`, `follow`, `info`, `hidden`, each with its `no` form.
- **Tiebreaks:** `length`, `chunk`, `pathname`, `begin`, `end`, `index`.
- **Colours:** every name in the man page's `--color` section, `-1`, 0–255, `#rrggbb`, ANSI names, and attributes such as `reverse` and `dim`.

### 2.2 Actions

| Tier | Actions |
|---|---|
| **T0: accept and exit** | `accept`, `accept-non-empty`, `abort`, `cancel`, `print(…)`, `ignore`, `become(…)` |
| **T0: move** | `up`, `down`, `up-match`, `down-match`, `first`/`top`, `last`, `page-up`, `page-down`, `half-page-up`, `half-page-down`, `pos(…)`, `offset-middle` |
| **T0: select** | `toggle`, `toggle-up`, `toggle-down`, `toggle-in`, `toggle-out`, `toggle-all`, `select`, `deselect`, `select-all`, `deselect-all`, `clear-multi`/`clear-selection` |
| **T0: edit** | `backward-char`, `forward-char`, `backward-word`, `forward-word`, `beginning-of-line`, `end-of-line`, `backward-delete-char`, `backward-delete-char/eof`, `delete-char`, `delete-char/eof`, `kill-line`, `kill-word`, `backward-kill-word`, `unix-line-discard`/`line-discard`, `unix-word-rubout`/`word-rubout`, `yank`, `put`, `put(…)`, `clear-query`, `clear-screen`, `prev-history`/`previous-history`, `next-history` |
| **T0: commands** | `execute(…)`, `execute-silent(…)`, `reload(…)`, `transform(…)`, `unbind(…)`, `rebind(…)` |
| **T0: state** | `toggle-sort`, `toggle-raw`, `exclude`, `exclude-multi`, `restore-excluded`, `search(…)`, `change-prompt(…)`, `change-query(…)`, `change-header(…)`, `change-nth(…)`, `change-with-nth(…)` |
| **T0: preview** | `toggle-preview`, `show-preview`, `hide-preview`, `toggle-preview-wrap`, `preview-up`, `preview-down`, `preview-page-up`, `preview-page-down`, `preview-half-page-up`, `preview-half-page-down`, `change-preview-window(…)`, `refresh-preview` |
| **T1** | `reload-sync(…)`, `preview(…)`, `change-preview(…)`, `preview-top`, `preview-bottom`, `enable-search`, `disable-search`, `toggle-search`, `replace-query`, `print-query`, `accept-or-print-query`, `jump`, `jump-accept`, `toggle-track`, `toggle-track-current`, `track-current` (`track`), `untrack-current`, `toggle-wrap`, `toggle-wrap-word`, `toggle-header`, `show-header`, `hide-header`, `toggle-input`, `show-input`, `hide-input`, `transform-query(…)`, `transform-prompt(…)`, `transform-header(…)`, `transform-with-nth(…)` (T0f), `transform-nth(…)`, `transform-search(…)`, `bg-transform(…)` (T0f), `change-multi`, `change-border-label(…)`, `change-preview-label(…)`, `change-footer(…)`, `change-list-label(…)`, `transform-border-label(…)`, `transform-preview-label(…)`, `transform-footer(…)`, `transform-list-label(…)`, `wait`, `best`, `close`, `offset-up`, `offset-down`, `toggle-hscroll`, `trigger(…)`, `toggle-bind(…)`, `prev-selected`/`up-selected`, `next-selected`/`down-selected` |
| **T2** | `enable-raw`, `disable-raw`, `bell`, `bg-cancel`, `toggle-zoom`, `toggle-multi-line`, `toggle-preview-wrap-word`, `backward-subword`, `forward-subword`, `kill-subword`, `backward-kill-subword`, `change-ghost(…)`, `change-pointer(…)`, `change-info-command(…)`, `change-header-lines(…)`, `change-input-label(…)`, `change-header-label(…)`, `change-footer-label(…)`, the `transform-…` counterparts of those seven (`transform-ghost`, `transform-pointer`, `transform-info-command`, `transform-header-lines`, `transform-input-label`, `transform-header-label`, `transform-footer-label`), every remaining `bg-transform-…` counterpart, every `preview2` counterpart |
| **Skip** | `execute-multi(…)`: deprecated, `{+}` replaced it. Parse it as `execute` |

T0 actions that do not appear in section 1 are there because they are default key bindings, or on my judgement. `become` is the main judgement call: the README documents it prominently, though none of the three plugins uses it.

Binding grammar that must parse [src]: `key:action+action`, comma-separated pairs, several keys per binding (`start,change:…`), `key:+action` to append, and all argument forms: `(…) […] {…} <…> ~…~ !…! @…@ #…# $…$ %…% ^…^ &…& *…* ;…; /…/ |…|` and the final `action:rest-of-string`.

### 2.3 Events

| Tier | Events |
|---|---|
| T0 | `start`, `load`, `change`, `focus`, `zero`, `resize`, `click-header` |
| T1 | `result`, `one`, `multi` (T0f), `backward-eof`, `every(N)` (used by one fzf-lua picker) |
| T2 | `result-final`, `jump`, `jump-cancel`, `click-footer` |

### 2.4 Keys

- **T0:** printable characters, `ctrl-a…z`, `alt-` + any character (case-sensitive: `alt-g` and `alt-G` differ), `ctrl-alt-a…z`, `f1`–`f12`, `enter`, `space`, `tab`, `shift-tab`/`btab`, `esc`, `bspace`/`bs`, `del`, `insert`, arrows, `home`, `end`, `page-up/down` (`pgup`, `pgdn`), `shift-` and `alt-` arrows, `alt-shift-up/down`, `shift-delete`, `ctrl-space`, `ctrl-/` (same as `ctrl-_`), `ctrl-\`, `ctrl-]`, `ctrl-^`/`ctrl-6`, `alt-enter`, `alt-space`, `alt-bspace`, `double-click`.
- **T1:** `left-click`, `right-click`, `shift-left-click`, `shift-right-click`, `scroll-up/down`, `shift-scroll-up/down`, `preview-scroll-up/down`, `ctrl-` arrows, `ctrl-backspace`.
- **T2:** the remaining `ctrl-alt-`, `ctrl-shift-`, `alt-shift-` and `ctrl-alt-shift-` navigation keys, `preview2-scroll-up/down`.

Default bindings are in `defaultKeymap()` in `src/terminal.go`; copy them exactly. Two are easy to miss: with `--history`, `ctrl-p`/`ctrl-n` move through history instead of matches, and an unbound `double-click` copies whatever `enter` does.

### 2.5 Placeholders

| Tier | Forms |
|---|---|
| T0 | `{}`, `{N}`, `{-N}`, `{A..B}`, `{N,M}`, `{q}`, `{n}`, `{+}`, `{+N}`, `{+n}`, `{f}`, `{+f}`, `{+f1}`, `\{}` (escaped) |
| T1 | `{*}` (all matches), `{*f}`, `{r}` (unquoted), `{s…}` (keep whitespace), `{+sf3..}` (T0f), `{q:1}`, `{q:2..}` |
| T2 | `{fzf:query}`, `{fzf:action}`, `{fzf:prompt}`, any-order flag combinations such as `{+nf}`, `{rnf}` |

- Values are single-quoted for the shell. Field forms strip surrounding whitespace.
- Fields come from the **original** line, not the `--with-nth` text [ran].
- With `--ansi`, colour codes are stripped from `{}` [ran].

### 2.6 Environment

| Direction | T0 | T1 | T2 |
|---|---|---|---|
| Read | `FZF_DEFAULT_COMMAND`, `FZF_DEFAULT_OPTS`, `FZF_DEFAULT_OPTS_FILE`, `SHELL`, `NO_COLOR` | `FZF_API_KEY` | |
| Given to children | `FZF_PREVIEW_LINES`, `FZF_PREVIEW_COLUMNS`, `LINES`/`COLUMNS` (preview), `FZF_QUERY`, `FZF_POS`, `FZF_KEY`, `FZF_NTH`, `FZF_CLICK_HEADER_NTH`, `FZF_CLICK_HEADER_WORD` | `FZF_ACTION`, `FZF_PROMPT`, `FZF_MATCH_COUNT`, `FZF_TOTAL_COUNT`, `FZF_SELECT_COUNT`, `FZF_CURRENT_ITEM`, `FZF_COLUMNS`, `FZF_LINES`, `FZF_WRAP`, `FZF_WITH_NTH`, `FZF_PREVIEW_TOP`, `FZF_PREVIEW_LEFT`, `FZF_PORT`, `FZF_SOCK`, `FZF_PREVIEW_LABEL`, `FZF_BORDER_LABEL` | `FZF_DIRECTION`, `FZF_INPUT_STATE`, `FZF_GHOST`, `FZF_POINTER`, `FZF_LIST_LABEL`, `FZF_INPUT_LABEL`, `FZF_HEADER_LABEL`, `FZF_FOOTER_LABEL`, `FZF_IDLE_TIME`, `FZF_IDLE_TIME_MS`, `FZF_RAW`, `FZF_INFO` (info command), `FZF_CLICK_HEADER_LINE`, `FZF_CLICK_HEADER_COLUMN`, `FZF_CLICK_FOOTER_LINE`, `FZF_CLICK_FOOTER_COLUMN`, `FZF_CLICK_FOOTER_WORD`, `FZF_PREVIEW2_LINES`, `FZF_PREVIEW2_COLUMNS`, `FZF_PREVIEW2_TOP`, `FZF_PREVIEW2_LEFT`, `FZF_PREVIEW2_LABEL` |

`FZF_CURRENT_ITEM` is left out when the item holds a NUL or exceeds 64 KB [src].

### 2.7 Exit codes (all T0)

| Code | Meaning |
|---|---|
| 0 | Accepted something |
| 1 | No match, including Enter on an empty list |
| 2 | Error: bad option, bad action, bad defaults file |
| 126 / 127 | `become` command not executable / not found |
| 130 | Esc, Ctrl-C |
| other | `become` replaces the process, so its exit code comes through |

### 2.8 Shell and editor integrations

| Item | Tier | Note |
|---|---|---|
| zsh and bash widgets and `**<TAB>` | T0 | Embed fzf's scripts, changing only the command name |
| `fzf` link on `PATH` | T0 | Needed by fzf.vim, fzf-tab and unmodified scripts |
| fzf.vim, fzf-lua, fzf-tab | T0 | No code to ship; test against them |
| fish widgets | T1 | The Ctrl-R widget needs about ten features nothing else needs |
| `fzf-tmux` script | T1 | Works unchanged if the link exists |
| `--listen` HTTP server | T1 | None of the three plugins uses it by default |
| Nushell | T2 | #4122 had 68 upvotes, so revisit after fish |
| `fzf-preview.sh`, Windows, winpty | Skip for now | A sample script; and Windows needs its own renderer |

## 3. Behaviours scripts rely on

### 3.1 Output order

Printed in this order, each ended by newline, or by NUL with `--print0` [src, ran]:

1. The query, with `--print-query`.
2. The key, with `--expect`. Enter gives an **empty line**.
3. Every `print(…)` string, in the order queued.
4. The selected items, or the current item if none are selected.

| Case | Output | Exit |
|---|---|---|
| `--print-query --expect=ctrl-a`, type `3`, Ctrl-A | `3`, `ctrl-a`, `3` | 0 |
| Same, type `9` (no match), Enter | `9`, empty line | 1 |
| Same, Esc | nothing, not even the query | 130 |
| `-1 --print-query --expect=ctrl-a -q a`, one match | `a`, empty line, `a` | 0 |
| `-0 --print-query --expect=ctrl-a -q zz`, no match | `zz`, empty line | 1 |
| `accept-or-print-query`, no match | the query | 0 |
| `--filter` with `--print-query --expect` | query, then items; **no** key line | 0 |

fzf-tab and fzf-lua both depend on "query printed, exit 1, no items".

### 3.2 Multi-select

- Items print in the order they were **selected**, not list order: selecting 4, then 2 printed `4`, `2`. `{+}` follows the same order [ran].
- `select-all` uses list order at that moment, so `--tac` reverses it.
- Selections survive query changes, even when hidden. With five items selected and a query matching none, Enter prints all five and exits 0.
- A `reload` clears selections. With `--id-nth 1`, a selected item was still returned after `reload-sync` [ran, one case].
- `-m=N` caps interactive selection only. `--filter` ignores it.

### 3.3 Input

- stdin is read unless it is a terminal. Then `FZF_DEFAULT_COMMAND` runs through `$SHELL -c`, or the built-in walker if that is unset.
- Keys come from `/dev/tty`, never stdin. `--force-tty-in` ignores a piped stdin.
- When stdin is a terminal and no scheme is given, the scheme silently becomes `path`, unless a `start` binding reloads or transforms. This changes ranking.
- Items are bytes. Invalid UTF-8 comes out unchanged, `\r` is kept, empty lines are items, and a missing final newline is fine [ran].
- `--header-lines` items are never matched or printed.
- The interface runs while input is still arriving. When fzf exits it kills the command it started; fzf-lua uses `FZF_DEFAULT_COMMAND` instead of a pipe for exactly this.

### 3.4 `--filter`

- Best match first by default. `+s` gives input order and streams results as they are read.
- `--tac` reverses ties, and the whole list under `+s`.
- Exit 0 with a match, 1 without.
- `--with-nth` limits what is searched, but the original line is printed. `--accept-nth` changes what is printed, as field lists or as a template such as `'{3}-{1}'`.
- `--read0` input is printed newline-separated unless `--print0` is also given.
- **Ranking is part of the contract.** Scripts take the first result (`fzf -f x | head -1`). `00-baseline.md` found that bfzf returns the same set as fzf but a different top 20 for two of three queries. That gap needs closing or an explicit decision.

### 3.5 `FZF_DEFAULT_OPTS`

- Order: the file named by `FZF_DEFAULT_OPTS_FILE`, then `FZF_DEFAULT_OPTS`, then the command line. Later wins for single values. `--bind`, `--color` and `--expect` accumulate.
- Parsed with shell-style quoting. `#` starts a comment, newlines separate, and `$HOME` is **not** expanded [ran].
- Any error exits 2 and names the variable. That includes `fzf --version` and `fzf --help`.
- A missing file named by `FZF_DEFAULT_OPTS_FILE` is an error, not ignored.
- Positional arguments are errors. Both `-fa` and `-f a` work.

### 3.6 `--select-1` and `--exit-0`

- Decided once, on the initial query, after input ends. More than one match opens the interface immediately, without waiting for the end of input.
- Selected items are transformed by `--accept-nth` as usual.

### 3.7 ANSI

- With `--ansi`, codes are parsed for display and **removed** from output, matching and placeholders.
- Without it they are plain text: they count in matching and are printed back.
- Previews are always rendered with colour. fzf also passes through sixel, Kitty and iTerm2 images; image preview is T1.

### 3.8 The stale-accept bug in fzf

`seq 5 | fzf --sync --print-query` given `3⏎` in one write returns query `3`, item `1`, exit 0. With 200,000 items and `1999⏎`, it also returns `1`. Binding `enter:wait+accept` gives the right answer [ran]. It affects pasted queries, keys typed before the interface is ready, and scripted input.

bff should finish the pending search before accepting. I found no script that could rely on the current behaviour.

## 4. Demand

### 4.1 Most-wanted open requests

Ordered by thumbs-up on the issue. Packaging and project-policy issues are left out (#2599 outdated Ubuntu package, 59; #4752 pull requests paused, 18).

| Issue | +1 | Request | Why it is still open |
|---|---|---|---|
| #3208, #1980 | 28 + 9 | Kitty / CSI-u keyboard protocol | Unanswered. **Not deep**: input decoder work |
| #1049 | 19 | Dates in Ctrl-R | Declined for speed in bash; since added for fish only |
| #4257 (and closed #2432) | 11 + 7 | Search columns that are not shown | **Architectural**: `--nth` works on the text `--with-nth` produced. Confirmed: `--with-nth 2 --nth 1` cannot find a hidden field 1 [ran] |
| #1407 | 11 | `Include` in SSH config completion | Script work |
| #2540 | 9 | Sort by a field | Unanswered. Needs an ordering beyond score |
| #2399 | 9 | Ctrl-R: run and prepare the next command | The maintainer likes it but saw no clean way to do it in the shell |
| #1996 | 8 | Preview height that fits its content | Unanswered; layout happens before preview output is known |
| #1643, #4339 | 8 + 3 | Highlighted matches in `--filter` | Unanswered. **Easy** |
| #4654 | 7 | Typo tolerance | Unanswered. **Architectural**: the matcher first rejects lines missing any query character |
| #2423 | 7 | Panel showing key bindings | The maintainer replied and it stayed open. Easy |
| #2452 | 6 | Accessibility | Unanswered |
| #4151 | 5 | Detect light or dark terminal | Labelled an enhancement. Easy |
| #4006 | 4 | Grid layout | Open, but "significant technical hurdles" given the list options |

### 4.2 Declined by choice

| Issue | +1 | Request | Reason given |
|---|---|---|---|
| #49, #492 | 20 + 5 | Remove duplicates | Preprocess instead; memory cost |
| #1591 | 19 | Copy text from the preview | Preview is for simple previews only |
| #1476 | 11 | Several columns of results | Not interested, then not trivial |
| #395 | 8 | Preselect entries | Now possible through `start` bindings |
| #1054 | 5 | Regex matching | Keep fzf small |
| #384 | 4 | Vim modes | "Clearly an overkill" |
| #2779 | 0 | JSON in and out | Use `jq`; fzf is a text filter |

### 4.3 Common complaints

By volume and comments, not votes:

1. **Shell integration breaks.** Version mismatch between script and binary, distribution packages that move files, or another tool taking Ctrl-R: #4211, #2943, #3703, #2790, #1304. One binary that embeds its scripts, plus a diagnostic command, answers most of this.
2. **Old distribution packages**: #2599 is the most-voted open issue.
3. **Memory and CPU on huge trees**: #4710, where the reporter saw 20 GB for 16M entries (the maintainer measured under 2 GB for 7M), and #4335. **Partly architectural**: every item stays in memory.
4. **Non-ASCII speed**: #2345. **Architectural**: lines with any non-ASCII character are stored as 4-byte code points, as the maintainer confirmed there.
5. **Terminal differences** in Vim, tmux, Windows and image previews: #1486, #2544, #3228.

Of the last 400 issues (since 2025-02-16), 60 were labelled bug, 23 windows and 7 shell; many carry no label.

One claim to retire: fzf **does** match composed and decomposed accents. In 0.77.0, `Täst` typed in composed form matched the decomposed line, and `Tast` matched both [ran]. Do not advertise that as an advantage.

## 5. Structured input: verdict

**The idea:** read JSON, CSV or NUL-separated records, search by column, return the whole record.

**Against leading with it**

- Demand is tiny. The JSON request (#2779) has no upvotes, no issue title mentions CSV, and "filter a specific column" (#4201) has none either.
- Most of it already works through `--with-nth`, `--nth`, `--accept-nth` and `jq`. Returning the whole record is what fzf does by default.
- NUL-separated records are not new. `--read0` is T0.
- It attracts a different user from the one with fzf muscle memory. It does nothing for Ctrl-R, Ctrl-T or fzf.vim.
- It opens an endless scope: nested JSON, types, sorting, table layout. VisiData and Nushell already live there.

**For it**

- The workarounds do lose data. `jq … | @tsv` with the record in a hidden column doubles backslashes, so the returned JSON was no longer the original [ran]. `fzf -d,` splits `"Doe, Jane"` and returned `"Doe` [ran].
- The most-voted related request, independent search and display columns, is something fzf cannot do without reworking its item model.

**Recommendation**

| When | What |
|---|---|
| First release, internal | Each item holds three things: original bytes, display text, search text with field offsets. Retrofitting this is what makes #4257 hard for fzf |
| Second release | One new flag, `--search-nth`, naming original-line fields to search whatever is displayed |
| Later, if asked for | `--csv` and `--jsonl` as input parsers over the same model, with column names from the header and the original record returned byte for byte |

## 6. Recommendation

### 6.1 Smallest first release people could switch to

**Audience: zsh and bash users on macOS and Linux, including those with fzf.vim, fzf-lua or fzf-tab.** That means the T0 set, and not fish.

1. The interactive finder with `--height`, `--layout`, `--border`, preview, multi-select, `--color`, header, footer and history.
2. The search syntax: fuzzy, `'exact`, `'boundary'`, `^prefix`, `suffix$`, `!not`, `|`, escaped spaces; the three schemes and every tiebreak; ranking equal to fzf's.
3. The binding engine with the T0 actions, events and placeholders. This is the largest piece and cannot be deferred: `:RG`, fzf-lua live grep and fzf-tab group switching all use `reload` or `transform`.
4. The walker with `--walker`, `--walker-root`, `--walker-skip`.
5. `bff --zsh`, `bff --bash`, and an opt-in command that installs the `fzf` link.

**Left out:** fish and Nushell widgets, `--tmux`, `--listen`, second preview, section labels, Windows.

One consequence: `--tmux` is T1, but users with it in `FZF_DEFAULT_OPTS` must still get a working finder, so it falls back to a normal window.

### 6.2 Policy for flags not built yet

- Parse all of 0.77. Unknown names still exit 2, as fzf does.
- Cosmetic options (labels, spinner, ghost text) are accepted and ignored.
- Options that change results or run commands (`--listen`, `--accept-nth`, `--tail`) exit 2 with "not supported yet". Never ignore these silently.
- `bff --compat` lists which are which.

### 6.3 Release gate

- Run fzf's own tests against bff. `ref/fzf/test` has 723 Ruby test methods across nine files; `FZF` is set to `bin/fzf` in `test/lib/common.rb`, so a bff binary can be dropped in. Start with `test_filter.rb` (28) and `test_core.rb` (276). Some check exact screen layout.
- Compare `--filter` output against fzf byte for byte across queries, schemes and tiebreaks.
- Drive the real plugins: `:Files`, `:RG`, `:Buffers`, `:Commands`; fzf-lua files, live grep and buffers; fzf-tab with groups; Ctrl-R with multi-line history.

### 6.4 Differentiators beyond speed

| # | Differentiator | Evidence | Hard for fzf? | Release |
|---|---|---|---|---|
| 1 | **Enter never accepts a stale result** | Section 3.8 | No; `wait` exists but is not the default | First |
| 2 | **Search hidden columns** (`--search-nth`) | 18 votes across #4257 and #2432 | Yes | Second |
| 3 | **Typo tolerance**, opt-in, ranked below exact matches | #4654, 7 votes; skim ships typo-tolerant algorithms | Yes | Second |
| 4 | **Kitty keyboard protocol** | 37 votes across #3208 and #1980 | No, but unanswered since 2020 | Second |
| 5 | **Shell setup that diagnoses itself** (`bff --doctor`: which binary, which script, who owns Ctrl-R) | The largest complaint group | No | First, if cheap |

Typo tolerance must stay off by default: it changes the matched set, which breaks `--select-1`, `--exit-0` and `--filter` scripts.

Dropped candidates: frecency (no votes, and 30 comments on #4789, which presents a separate SQLite tool), grid layout, regex mode, vim modes.

## 7. Not verified

- The plugins were read, not run. The flag lists come from source, and dynamically built flags could be missing.
- zsh and bash alias behaviour was tested. Fish was not; there an alias is a function, so its widgets may well pick it up.
- Image passthrough was not confirmed by running, and `--id-nth` was tried in one case only.
- fzf's Ruby tests were counted, not run against another binary.
- GitHub code-search counts are estimates. Reaction counts favour old issues.
- "Unanswered" means no comment by the maintainer on that issue. They may have answered elsewhere.
- Older plugin releases, and other tools that call fzf (zoxide, navi, forgit, yazi), were not checked.
- "Architectural" is my reading of the source, except #2345 and #4006, where the maintainer says so.
