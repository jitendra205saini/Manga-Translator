# Manga Translator architecture · v2.13.0

[English guide](../README.md) · [Hinglish guide](../README.hinglish.md) · [Cache tests](../tests/test_cache.py)

The extension owns the page you see. A Windows process owns the saved translations. A reader can remove an image from the DOM, recreate it on scroll, or reload the whole chapter. Each case reaches a different part of the system.

## 1. System overview

```mermaid
flowchart LR
    subgraph Browser
        P["Popup and keyboard shortcuts"] --> C["content.js<br/>Watch, queue and replace images"]
        C <-->|Messages| B["background.js<br/>Fetch images and contact server"]
    end
    subgraph Windows
        T["tray.py"] --> R["run.py · Uvicorn"]
        R --> S["server.py · FastAPI"]
        S --> X["translator.py"]
        X <--> D[("RAM and disk cache")]
        X --> O["Detection and OCR"]
        O --> L["llm.py · batching and context"]
        O --> E["Erase original text"]
        L --> H["render.py · Hindi layout"]
        E --> H
        H --> X
    end
    B <-->|HTTP 127.0.0.1:47391| S
    L --> A["Gemini or Groq"]
    L --> I["Local IndicTrans2"]
    X --> F["Optional backup API or NLLB"]
```

The installed app starts `server/tray.py`. It monitors the server and checks for updates. `run.py` binds to loopback and writes `server.log`. The default installation root is `%LOCALAPPDATA%\Programs\Manga Translator`. A source checkout has its own `server/` directory. Only one server can hold port 47391.

## 2. Opening a page again

On MangaFire chapter routes with a continuous strip, React removes the original images outside a sliding window. The extension keeps a separate image per numbered container and ignores native copies in the translation queue. A temporary same-origin frame scrolls to missing indices and collects the rendered image URLs. Discovery stops on completion, timeout, navigation or OFF. Missing indices count as deferred and block incomplete offline saves. The frame may update the site's own progress. Browser frame restrictions or a reader layout change can limit discovery to manually visited pages.

```mermaid
sequenceDiagram
    participant C as Content script
    participant B as Background script
    participant S as Local server
    participant D as Cache
    alt Recent URL still in this document
        C->>C: Restore Hindi image
    else Normal request with a URL
        C->>B: Send image details and neighbours
        B->>S: POST /translate with cacheOnly
        S->>D: Look up URL and source language
        alt Saved URL
            D-->>S: Page and optional patches
            S-->>B: Saved result
        else Miss
            S-->>B: cached = false
            B->>S: Send image or source URL and available strips
            S->>D: Check pixels, then legacy bytes
            alt Content found
                S->>D: Record the new URL
            else New content
                S->>S: Join existing job or run the pipeline
                S->>D: Save completed page and URL reference
            end
            S-->>B: Page result
        end
        B-->>C: Return result
        C->>C: Apply Hindi and neighbour patches
    end
```

- The observer and three-second scan defer pages below the reading window. Every 150 ms of scrolling, the reader estimates four seconds of forward movement. The lookahead starts at two viewport heights or 1,800 px, whichever is larger, and caps at 8,000 px. Deferred pages count toward chapter progress. **Translate full chapter** and **Save chapter** queue all eligible pages for the current chapter. Saving still requires completed translations.
- The queue sorts by vertical position and runs up to eight jobs. Replies are applied in dispatch order. A slow job checks for a saved result every eight seconds. An attempt times out after 75 seconds. The first retry keeps its place for three seconds. Subsequent retries run after 10, 25 and 45 seconds, then once a minute so a failed page cannot block the whole chapter. Provider limits have separate retry timers.
- `MutationObserver` watches inserted images, `src`, `srcset` and common lazy attributes. `originals` tracks individual elements. `recent` keeps up to 40 HTTP(S) URLs in the current document. Turning translation off restores originals and clears this map. A new document can still use the server cache.
- For ordinary HTTP images the content script probes the URL cache before copying the canvas. On a URL miss, the background script tries available canvas data, browser download, server download and finally a cropped screenshot when the full image is visible in the active tab.
- Once at least three pages have been checked and the last page ends within one screen below the viewport, a visible reader with an idle queue can prefetch up to four next-chapter images. It checks the final same-origin chapter URL and uses it for context and relative image URLs. The worker checks the source tab before each image and probes the cache before downloading. Navigation, errors and provider cooldowns stop subsequent requests. An in-flight request can still finish and use provider quota.
- New translations record missing neighbours when detections reach within 16 px of the top or bottom. On a later lookup with that neighbour loaded, the reader and server bypass the incomplete URL hit and check the context-specific image cache. Older cached images without this metadata remain readable.

## 3. Translation pipeline

```mermaid
flowchart TD
    A["Decode RGB and check cache"] --> B["Stitch available neighbour strips"]
    B --> C["Detect bubbles and text regions"]
    C --> D["Select language and run OCR"]
    D --> G["Group lines and assign bubble ownership"]
    G --> Q{"Text to translate?"}
    Q -->|Yes| T["Translate grouped dialogue"]
    Q -->|Yes| E["Mask and erase text"]
    T --> R["Fit Devanagari text to regions"]
    E --> R
    R --> P["Crop page and build spill patches"]
    P --> S["Save eligible result and return PNG"]
    Q -->|No| N["Return original strip or no replacement"]
```

In Auto mode the server remembers a series language after two matching votes from pages with enough text. It can recheck weak OCR. A fixed language skips detection. Local-only English translation can select English directly. Windows OCR, Japanese manga-ocr and Korean or Chinese PaddleOCR play different roles depending on language and model availability.

The renderer uses masks and manga-tuned LaMa for artwork. It fits text to bubble geometry and attempts to preserve colour, rotation, blur and chat usernames. A narrow bubble or noisy OCR can still produce poor line breaks. The browser receives a base64 PNG, even when the stored response is compressed.

On stitched pages, the server groups the full image before selecting bubbles by centre. Only bubbles belonging to the current strip go through English crop OCR. The crop still includes neighbouring pixels. PaddleOCR uses a lookup table to normalize BGR bytes and passes contiguous tensors to ONNX. GPU detection holds the shared DirectML lock. CPU line recognition releases it so another page can use the GPU for inpainting.

## 4. Webtoon strips and split bubbles

The three-second scan checks for newly loaded neighbours when the main queue is idle. It reuses deferred patches or requests one clipped page at a time. The old translation stays visible during repair. Each page gets up to three attempts, excluding provider cooldowns. Offline export waits for deferred patches.

The v2.12.0 server was tested with the saved 1,280 × 27,360 webtoon split at rows 1670, 3650, 5890, 8510, 12000, 15500, 17540, 19960 and 23000. Forward and reverse cache reads matched for all ten strips, including five patches. The browser-side timing cases are covered by simulated reader tests.

Many sites cut one long webtoon into several images. A speech bubble can then be split in two, and each half alone is unreadable. The extension finds images stacked directly above and below (width within 15%, at least half the current width overlapping horizontally, gap greater than −5 px and under 40 px) and sends them along.

```mermaid
flowchart LR
    subgraph Browser
        A["Image A"] --- B["Image B<br/>(being translated)"] --- C["Image C"]
    end

    subgraph Server
        S1["Stitch:<br/>bottom of A + B + top of C"] --> S2["Detect and translate<br/>the whole stitched strip"]
        S2 --> S3{"Bubble centre<br/>inside B?"}
        S3 -->|yes| S4["B draws it,<br/>even the part outside B"]
        S3 -->|no| S5["Skip: A or C<br/>will draw it"]
        S4 --> S6["Return B<br/>+ patch for A (up)<br/>+ patch for C (down)"]
    end

    B --> S1
    S6 --> R["content.js pastes each patch<br/>onto A or C, only where pixels changed"]
```

The browser collects up to four loaded HTTP(S) images on each side, stopping once their scaled heights reach 500 px. The first pass uses up to 500 px per side. If a box crosses the join and reaches within 16 px of the outer crop edge, the detector can retry once with up to 1,000 px on affected sides using already supplied images. It accepts extensions with matching labels and overlapping geometry. Missing neighbours and missed initial detections cannot be recovered this way. A stitched page with no owned bubbles can still return an image so the browser can apply patches.

Each strip uses the detected centre to decide which bubbles to translate. Different detections on adjacent strips can still disagree. Patches can arrive before or after the neighbour itself is translated; `content.js` keeps them and redraws the neighbour whenever either side changes. Thin strips between pages (40 px and up) are translated too, because a bubble can sit right on them.

### Sound effects and site credits

Before erasure or translation, the server checks free-standing text for domain names and scan credits. A readable domain can serve as a visual reference for similarly sized boxes on the same stitched image. The filter compares edge patterns with normalized correlation (threshold 0.60). It excludes detected speech and known sound words from visual matching. It can retry English OCR on up to three wide, unreadable regions. A failed retry leaves the region available to the translator.

For English artwork outside bubbles, 23 standalone sound words and the cry “UGH AH” have Hindi fallbacks when the provider returns blank or repeats the source. The matcher accepts an SFX prefix, stretched vowels, spaced letters and up to four identical beats. Existing Hindi is preserved. The prompt distinguishes action labels from audible effects. The English OCR retry also considers compact crops within the same three-region budget. Tilted free-standing effects rotate on a local transparent tile before fitting to the box. This stage needs a detected box and cannot recover every stylised sound.

In an offline check of [the saved webtoon](webtoon-en.jpg), six free-text credit or logo boxes were excluded, including the unreadable watermark below the ship. All eight detected speech groups remained. This is one example, not an accuracy estimate. Existing cached pages require a manual retry to use the new filter.

### Hindi lettering

For text on artwork, `inpaint.letter_mask` labels dark and light regions separately. It checks each component's dimensions and density once, then looks up the result for each pixel. The background label is always excluded. This avoids scanning the entire crop for every letter.

For non-flat free text, `artwork_limits` restricts both erase passes to the detected box plus a 2–5 pixel margin. Black-hat and top-hat filters identify thin contrasting strokes connected to the expanded crop edge. Both passes reuse the same protection mask. This heuristic can miss enclosed details or retain text touching a drawing. It does not identify faces or hair.

The renderer estimates row heights from a balanced wrap and measures continuous spans inside the mask. For 2–9 lines and up to 40 words, it scores whole-word breaks against those widths, with penalties for isolated short endings and Hindi postpositions at the start of a line. Balanced and oval layouts remain available as fallbacks. Each candidate must fit the actual shaped glyph bounds, including strokes, across the full height of each row. After choosing the font size, the renderer tries extra line spacing and keeps it only if all rows still fit. SFX skip the dialogue-specific adjustments. If the minimum size fails, the renderer can scale a complete shaped block.

### English dialogue recovery

Before grouping, the strip owning a bubble's center can retry up to three outline-only crops with local PaddleOCR. Existing text regions and recoverable page OCR take priority. The retry skips low-contrast interiors and doubles small crops under 160 pixels on both axes. In-bounds lines with at least two Latin letters and confidence of 0.80 or higher pass through the credit filter and return to page coordinates. Groups built entirely from these lines skip the usual second crop scan. No outline means no retry.

### Korean effects on artwork

After strip ownership is resolved, compact free-text boxes can use the Korean Paddle recognizer on the stitched image. A confident existing reading or agreement across several width and slant variants can select a known sound. The dictionary never applies to speech. Recognition is capped at three crops per strip. A sound crossing a seam needs a complete detected box in the joined image. When every group has a local sound, the server skips translation providers. Bright lettering on dark art receives extra cleanup inside the artwork protection mask.

## 5. Translation providers

For English dialogue, `_meaning_hint` adds a `possible_meaning` field to matching online prompt items. Standalone phrases use exact normalized matches. A few grammatical patterns cover double negatives, involuntary reactions and conditional sentences. The source stays intact. The quality pass checks specific literal Hindi renderings of “I've got your back” and “I couldn't care less” in the shared retry batch. Other ambiguous readings remain model choices.

For selected short English replies, the first online prompt links the immediately preceding question on the same page by its batch ID. The first target can instead receive the last saved turn from this chapter if it is a question without a thought or narration tag. This is a hint because cached requests can arrive out of reading order. Retry batches use the original neighbors' source and Hindi when available. They never derive question links from the reduced target list.

For named speaker and listener pairs, the online quality pass checks common direct English questions against the saved directional form of address. It uses the existing retry batch and keeps the original delivery style. The check skips ambiguous forms, several common group addresses, and styles other than normal speech and whispers. Replacing an established form requires two agreeing normal or whispered lines in the same batch with no conflicting evidence. This can delay a genuine change in relationship.

Selective retries can include a speaker, listener, delivery style and one nearby accepted Hindi line on each side. The search stays within two positions on the same page and stops at narration. It skips flagged lines and sound effects. Context is attached to the renumbered retry target and never becomes a separate translation request. The final dialogue history records known speaker and listener pairs. Thoughts and narration omit the listener. Temporary retry context is not persisted.

Before translation, the English PaddleOCR path retains each detected contour’s oriented rectangle. For recognition scores below 0.90, it retries up to four elongated lines tilted 8–55 degrees per recognition call in one CPU batch. It requires a score of at least 0.80, an improvement of at least 0.04 and at least 85% of the original letter count. This preserves the original page boxes and does not run detection again. It cannot recover a line with no detected contour. Tests use local models when available and allow an omitted final exclamation mark.

Gemini and Groq share one selective retry for missing or damaged text and dialogue checks. Rules cover a small set of English negative commands, Hindi first-person agreement and specific formal apologies and offers. Known character gender takes priority over line metadata. The retry includes correction hints and the affected page images when vision is enabled. A failed correction keeps the initial wording except for corrupt output and detected reversed commands, which are suppressed. These checks do not validate general semantic accuracy.

After name normalization, the vocabulary pass skips respectful lines, whispers, thoughts, narration, scary and elegant dialogue. Address memory groups inflected pronouns by speaker and listener. It ignores thoughts, narration and sound effects. Conflicting forms for the same direction within a batch leave the previous preference unchanged.

`server/llm.py` batches jobs that share a series, chapter, source language and Fast mode. Defaults are six pages and a 0.6-second collection window. Each chapter runs batches in server queue order. Different chapters can run concurrently. Queue order can differ from reading order when OCR finishes out of order.

The server shares character names and gender across a series. It stores the last eight dialogue pairs, a short summary and up to 20 speaker-to-listener forms of address for each of the 12 most recently updated chapters. The chapter key hashes the URL path and selected chapter query fields. Sites with opaque routing or per-page paths may need site-specific matching.

When the URL has an explicit integer chapter or episode number, the prompt can use the preceding chapter's saved summary and forms of address. Each translated chapter carries forward up to 20 directional forms, with current dialogue taking priority. Recent dialogue stays within its own chapter. The server writes memory to a temporary file before replacing `memory.json`. Older series records retain names and gender. Existing cached images bypass prompt generation.

Gemini and Groq may report up to three named terms per line. The server checks the source phrase against the OCR and its Hindi spelling against the same final line. It ignores marked sound effects. Each series retains up to 128 recently used entries, keeping the first accepted spelling while the entry remains stored. Up to 16 matching phrases go into the next prompt without a separate API call. The vocabulary pass protects matched Hindi terms. A different model rendering is not forcibly replaced, and unreadable OCR can prevent a match.

```mermaid
flowchart TD
    J["Compatible jobs"] --> A["Try configured providers"]
    A --> B{"Usable result?"}
    B -->|Yes| R["Render and cache eligible page"]
    B -->|No| C{"Recent Gemini busy response?"}
    C -->|Yes| W["Ask browser to retry"]
    C -->|No| D{"English backup enabled with key?"}
    D -->|Yes| E["Backup web API"]
    D -->|No| F["Try optional NLLB"]
    E -->|Success| R
    F -->|Success| R
    F -->|Unavailable| X["Return original with skip status"]
```

The usual order is Gemini, local IndicTrans2 if enabled, then Groq. Local AI is inserted after Gemini or first when Gemini is disabled. The popup starts with Local AI and Backup off. Fast mode favours Flash-Lite. Gemini key rotation, pacing, model selection and retry logic live in `llm.py`. A rate limit can return `retry_after` before the fallback path runs. A failed web backup can return an error.

The installer downloads IndicTrans2 for English. `SETUP.bat nllb` adds the optional NLLB dependencies and model for a developer checkout. The backup web API is a separate English text service.

### Provider settings and retries

| Setting | How the code uses it |
|---|---|
| `gemini.api_key`, `groq.api_key` | Credentials for enabled providers. Use the setup page for key entry and Gemini key checks. |
| `gemini.model`, `groq.model` | Model candidates. The active configuration can differ from [the sample](../server/config.example.json). |
| `groq.vision_models` | Models that can receive a marked page with the prompt |
| `image_max_side` | Maximum side for the marked image sent to a vision model. The sample uses 1024 px. |
| `batch_pages`, `batch_wait` | Maximum group size and collection time in seconds |
| `gemini_rpm`, `groq_rpm` | Request pacing settings. Code defaults are 14 per Gemini key and 25 for Groq. Actual service limits can differ. |
| `backup.api_key`, `backup.url` | Separate credentials and endpoint for English text backup |

A Gemini key may be temporarily unavailable while another key remains usable. The server distinguishes invalid keys, rate limits and temporary congestion. It can retry missing translations for individual bubbles. Check the popup for the current wait time and the setup page for key status.

## 6. Local HTTP interface

| Route | Purpose |
|---|---|
| `GET /health` | Version, provider states, usage, GPU and key status |
| `GET /setup` | Local settings page |
| `GET /config` and `POST /config` | Read masked settings or update configuration |
| `POST /keys/test` | Check configured keys |
| `POST /translate` | Probe, load or translate a page |
| `POST /edit` | Load source and Hindi lines or save corrections for the current page revision |

`/translate` accepts `url` as the original image identity, `page_url` for series context, `image` for base64 data or `src` for server download. `prev_images` and `next_images` carry neighbouring strips. `lang`, `fast`, `gemini`, `groq`, `local` and `backup` affect processing. A `cacheOnly` miss returns `{"cached": false}`. A normal `fresh` request bypasses saved lookups. Use the right-click action to replace an outdated result.

## 7. Cache keys and recovery

The editor stores source text, Hindi, style marks, geometry, a mask of changed pixels, original pixels under that mask and original stitched margins inside the compressed page record. This increases disk usage. The server removes this data from normal translation responses and the RAM cache. The extension sends the URL, language choice, revision and changed line indexes to the local server. A stale revision fails without writing. The renderer reconstructs the original, redraws locally, rebuilds split-bubble patches and atomically replaces the page record. URL aliases of that record share edits. Offline library snapshots are independent. Explicit retranslation, a changed page key or clearing the cache can supersede a correction.

Before decoding, the server groups concurrent requests by the SHA-256 digest of the input bytes and the existing language, version and neighbour suffix. Each caller still saves its own URL reference. Cancelling a waiter leaves shared work running. Manual retranslation bypasses this grouping.

A process-local index keeps up to 1,024 byte-to-pixel digest pairs without storing decoded images. Known inputs can look up the pixel cache before decoding. If the saved result is missing, the image is decoded again. A restart clears this index and leaves the on-disk format unchanged.

| Layer | Identity | Behaviour |
|---|---|---|
| Document | Element or recent image URL | Restores images during scrolling |
| URL | MD5 of exact URL, language choice and cache version | Reads a saved page or follows one `page_key` reference |
| Content | SHA-256 of RGB dimensions and pixels, language choice and cache version | Reuses identical decoded pages across URLs or lossless encodings |
| Neighbour context | Optional suffix from ordered neighbour byte hashes with a separator | Different strips can produce different content keys |
| Legacy | MD5 of original bytes with the same language, version and context suffix | Reads older JSON pages after a pixel miss |
| In progress | Content key | Concurrent ordinary requests can await one translation |

The server keeps 20 recent **entries**, including URL aliases. Cache format `v9` is independent of app version `2.13.0`. New `p_*.json.gz` files contain gzip-compressed JSON. URL records and legacy pages use plain JSON. Successful backup, local and NLLB pages are eligible. A detector-confirmed empty standalone page stores a small no_text marker. Neighbour context overrides that marker so split bubbles can still be drawn. Errors and `skip` results are excluded.

Writes use a temporary file in the cache directory followed by atomic replacement. A permission error triggers up to three retries after 50, 200 and 500 ms. If the page write still fails, `save_failed` marks that response and a URL record can hold a full fallback copy. Disk failure can still prevent persistence. Check `server.log` for `[cache] save fail`.

There is no automatic disk eviction. Existing pages stay in their original format. URL hits happen before pixel validation. A reader that changes artwork at a stable URL can show a stale page. Changed pixels, language settings or neighbour bytes can cause a miss. Provider and Fast mode switches do not invalidate a saved page.

## 8. Files

| File | Role |
|---|---|
| `extension/content.js` | Finds pages (including lazy ones), queue in reading order, overlays, webtoon neighbours and patches, retries, next-chapter prefetch, Alt+O |
| `extension/background.js` | Downloads images with the right Referer, screenshot fallback, talks to the server, right-click menu |
| `extension/popup.html`, `popup.js` | On/off, language, Fast mode, Backup switch, progress, usage, versions |
| `server/server.py` | FastAPI app: `/translate`, `/health`, `/config`, `/setup`; request validation and local setup |
| `server/translator.py` | The translation pipeline, stitching, ownership, caches |
| `server/ocr_windows.py` | Windows 11 OCR |
| `server/paddle_ocr.py` | PaddleOCR detection and CPU recognition for Korean, Chinese and English bubble crops |
| `server/mangaocr.py` | manga-ocr (ONNX) for Japanese |
| `server/detector.py` | RT-DETR-v2 bubble and text detector (ONNX, DirectML GPU) |
| `server/inpaint.py` | Manga-tuned LaMa inpainting (ONNX) and text masks |
| `server/render.py` | Erasing, fitting and drawing Hindi text |
| `server/llm.py` | Prompt, batcher, Gemini / Groq calls, key rotation, pacing, limits, series memory, usage |
| `server/backup_api.py` | Backup translator (English only) |
| `server/nllb.py` | Optional offline NLLB-200 |
| `server/tray.py`, `run.py` | Tray icon, starting and restarting the server, update check |
| `installer/` | Inno Setup script, install / stop scripts, signed Firefox add-on |
| `server/indictrans.py` and `server/casual.py` | Local English translation and conversational Hindi wording |
| `tests/test_cache.py` | Isolated cache tests with mocked translation providers |
| `tests/reader.test.cjs` | Simulated ordering, retries, timeout and saved response recovery |

## 9. Data and privacy

The server directory holds `config.json` (keys and settings), `memory.json` (series context), `usage.json` (counters), `cache/` (translated pages), `models/` and `server.log`. Logs can contain dialogue. Keep these files private. Back up the cache as a directory so references and page data stay together. Uninstalling removes the installed application directory.

Vision providers can receive marked page images, dialogue and series context. Text providers receive text. To process English pages locally after downloading the models, enable Local AI and disable Gemini, Groq and Backup. Fetching manga pages and checking for updates can still require a network connection.

## 10. Offline library

The reader requests ordered PNG dimensions from `GET /library/layout/{key}` before displaying lazy-loaded pages. It tracks the page just below the toolbar and saves the fraction already scrolled through that page in SQLite after a 300 ms pause. Older bookmarks default to the top of the page. Browser history stores the chapter ID so refresh can reopen the reader.

The popup starts an explicit save in the current content script. The script waits for pending patch draws, checks for missing previously processed image URLs, then sorts images by page position and sends each rendered Hindi PNG or original text-free page through the background worker. The worker uses the chapter URL hash as its ID and sends the tab title and site name to the local server. Pages never seen by the extension cannot be counted.

The local reader at [Offline library](http://127.0.0.1:47391/library) reads server/library/books.sqlite3. This file is separate from the translation cache. Images are keyed by SHA-256 and a transaction publishes the ordered page list only when all images exist. A shorter list cannot overwrite a longer save. Unreferenced uploads older than a day are collected on the next successful save.

Opening a chapter records the last page and reading time. Removing it clears its history and favourite flag while retaining images used by other chapters. The library is excluded from Git and installer inputs. Quit the app and back up the library directory before uninstalling.
