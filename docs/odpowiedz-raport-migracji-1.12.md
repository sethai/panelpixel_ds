# Odpowiedź na raport z próby migracji (Panel & Piksel 1.11.0 → 1.12.0)

> Raport: „Panel & Piksel 1.11.0 — raport z próby migracji aplikacji React” (DoRoboty.ai, gałąź `redesign`, 2026-12-02).
> Decyzje: właściciel systemu, Konrad Kosiorek, 2026-12-02. Wersja z poprawkami: **1.12.0**.

## 1. Błędy w narzędziach

| # | Stan w 1.12.0 |
|---|---|
| B1 | **Naprawione.** `render_check.py` czyta wynik wyłącznie z `<pre id="out">`, `json.loads` jest zabezpieczony; niedokończony audyt kończy się komunikatem „AUDYT NIE ZAKOŃCZYŁ SIĘ — sprawdź ręcznie” i kodem wyjścia 1. Raport podaje liczbę pominiętych kontrolek i limit (`--max`, domyślnie 80). |
| B2 | **Naprawione.** Test fontów sprawdza `document.fonts` (rodzina zadeklarowana i ściana `loaded`) — statusy `OK` / `NIEZADEKLAROWANY` / `NIE ZAŁADOWANY`, brak fontu to błąd. |
| B3 | **Naprawione.** `render_check.py --url … [--routes trasy.txt] [--wait "main h1"]` steruje Chrome przez DevTools Protocol w jednej karcie (skrypty aplikacji działają, 390 px przez emulację urządzenia, audyt kliknięć przeładowuje adres przed każdą kontrolką). `check_screen.py --url` sprawdza wyrenderowany DOM i arkusze z tego samego serwera. Przepis migracji SPA w SKILL.md krok 0.5 i design.md §9.5. |
| B4 | **Naprawione.** `check_screen.py` pomija `--tw-*` i kolory w pełni przezroczyste; nowe opcje `--ignore-selector`, `--ignore-file`, `--json`, `--baseline` (pokazuje tylko nowe i naprawione uwagi). |

## 2. Dokumentacja skillu

| # | Stan |
|---|---|
| D1 | `.callout-danger` usunięty ze ściągi stanów; wpisany `.notice.notice-error`. |
| D2 | Brakująca ikona → kandydat (§0.5); skill nie każe edytować `build_icons.py`. |
| D3 | W design.md („Start dla agenta”) pliki tylko z repozytorium systemu są oznaczone; adres repozytorium podany. |
| D4 | SKILL.md krok 0.2: Tailwind v4 (`@layer` + `@import` + adapter) i v3 (`theme.extend`) osobno. |
| D5 | Bundler → `src/panel-piksel/` + import w pliku wejściowym; `public/` tylko dla czystego HTML. |
| D6 | design.md §3.1: fonty lokalnie (`fonts.css`), Google Fonts jako opcja. |

## 3. Integracja z frameworkiem

| # | Stan |
|---|---|
| I1 | Tokeny przemianowane: `--border` → `--frame`, `--shadow-sm/md/lg` → `--depth-*`, `--font-sans` → `--font-text`, `--chart-1…4` → `--chart-cat-1…4`. Stare nazwy zostają jako aliasy w `@layer panel-piksel-legacy` (host wygrywa) do 2.0; `check_screen.py` ostrzega. Adapter `tokens.tailwind-v4.css` (`@theme inline`, przedrostek `pp-`). Tabela kolizji: design.md §9.4. |
| I2 | `components.css` i `icons.css` w `@layer panel-piksel`. Kolejność dla Tailwind v4: `@layer panel-piksel-legacy, theme, base, panel-piksel-base, panel-piksel, components, utilities;` |
| I3 | `body`, `fieldset`, `legend` w opcjonalnym `base.css` (`@layer panel-piksel-base`); przy stopniowej migracji `class="pp-root"` na kontenerze. |
| I4 | Tabela kontraktów stanów (ARIA + odpowiedniki `data-*`) i lista skryptów bezpiecznych / niebezpiecznych w SPA (§9.5); `destroy(root)` we wszystkich skryptach (`ppUi`, `ppListControls`, `ppTableSort`, `ppCharts`). Zachowanie po stronie aplikacji to **oficjalny tryb**. |
| I5 | `fonts.css` + `fonts/` (Archivo 400–900 + kursywa 400, Press Start 2P; `latin` + `latin-ext`; OFL). |
| I6 | `.modal` / `.drawer` działają na `div[role=dialog]` + `.modal-backdrop`; lista wyboru z biblioteki `.select-trigger` + `.listbox` + `.option`; odpowiedniki `[data-selected]`, `[data-checked]`, `[data-highlighted]`, `[data-disabled]`, `[data-state]`, `[data-open]` w CSS. |
| I7 | Lista klas wartych sprawdzenia pod kątem kolizji (design.md §9.4, SKILL.md krok 0.2). Prefiks klas — świadomie nie (decyzja 2026-12-02). |
| I8 | SKILL.md krok 0.4 i design.md §9.5: zachowaj elementy i atrybuty analityki, uzgodnij termin z właścicielem eksperymentu A/B. |

## 4. Kandydaci — wszyscy przyjęci jako testowi (`components.json`, od 1.12)

K1 `.app-shell` / `.app-nav` · K2 `ol.timeline` · K3 `.btn-danger` · K4 `.chip-remove` (+ `list-controls.js` tworzy taki chip) · K5 `nav.tabs` z linkami `aria-current="page"` · K6 `nav.toc[data-toc]` · K7 `.choice-card` · K8 `.badge-status[data-status]` · K9 `dl.desc` + `dd[data-empty]` · K10 `.score` · K11 `.doc-preview` · K12 `.map-pin` (+ legenda; mapa z biblioteki hosta) · K13 `.skip-link` · K14 przepis „Ekran awarii aplikacji” (`screen-recipes.md`) · K15 `ppCelebrate(el)` (liczy się jako głośny element, wyłączone przy `prefers-reduced-motion`).

Ikony (13): `bookmark`, `briefcase`, `users`, `building`, `settings`, `dashboard`, `logout`, `file`, `monitor`, `arrow-right`, `refresh`, `map`, `bot` — w wersji `.icon .i-*` i kolorowej `.sprite .s-*`.

Wzory: `examples/komponenty.html#aplikacja`; specyfikacja: design.md §6.1–6.3, §6.11, §6.14, §6.16, §6.25, §8; karty dokumentacji K30, K31.

## 5. Odpowiedzi na pytania (design.md §0.6a)

1. Ilustracja nie-pikselowa — **tak**, jako jedyny głośny element w ramce `.panel` (tło `--paper`, kolory zbliżone do palety); nowe ilustracje najlepiej pikselowe.
2. `.search-main` bez kolorowego cienia **nie** jest głośnym elementem — ilustracja hero + wyszukiwarka z cieniem `--depth-md` są w porządku.
3. Wariant „ten sam wygląd i ARIA, zachowanie po stronie aplikacji” — **tak, oficjalny tryb** (§9.5).
4. Komponenty `testowy` — **wolno używać w produkcie**; migracja nie czeka na `stabilny`.
5. Tryb ciemny — **nie** włączaj `data-theme="auto"` przy migracji; zostań przy jasnym.

## Czego nie sprawdzono

- Adapter `tokens.tailwind-v4.css` i kolejność `@layer` nie zostały uruchomione w projekcie z Tailwind v4 (brak takiego projektu w repozytorium systemu) — sprawdź build hosta.
- Zachowanie skryptów wewnątrz Reacta (poza testem `destroy` → `initAll` na statycznej stronie).
- Czytnik ekranu dla nowych komponentów (status `testowy` — brak testu z czytnikiem w `missing`).
