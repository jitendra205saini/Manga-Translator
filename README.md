<div align="center">

<img src="extension/icons/icon128.png" width="110" alt="Manga Translator logo">

# Manga Translator

**Read manga, manhwa and comics in natural, casual Hindi, right in your browser.**

Japanese · Korean · Chinese · English → हिन्दी

<a href="https://github.com/jitendra205saini/Manga-Translator/blob/main/server/version.txt"><img alt="version" src="https://img.shields.io/badge/version-v2.18.0-blue"></a>
<a href="https://www.python.org/downloads/"><img alt="python" src="https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white"></a>
<a href="https://github.com/jitendra205saini/Manga-Translator/blob/main/README.md#installation"><img alt="platform" src="https://img.shields.io/badge/platform-Windows%2011-0078D6?logo=windows&logoColor=white"></a>
<a href="https://github.com/jitendra205saini/Manga-Translator/blob/main/README.md#installation"><img alt="firefox" src="https://img.shields.io/badge/Firefox-supported-FF7139?logo=firefoxbrowser&logoColor=white"></a>
<a href="https://github.com/jitendra205saini/Manga-Translator/blob/main/README.md#installation"><img alt="chrome" src="https://img.shields.io/badge/Chrome-supported-4285F4?logo=googlechrome&logoColor=white"></a>
<a href="https://github.com/jitendra205saini/Manga-Translator/blob/main/README.md#tech-stack"><img alt="ai" src="https://img.shields.io/badge/AI-Gemini%20%7C%20Groq%20%7C%20IndicTrans2-8E75B2"></a>
<a href="https://github.com/jitendra205saini/Manga-Translator/blob/main/LICENSE"><img alt="license" src="https://img.shields.io/badge/license-MIT-green"></a>

[`manga`](https://github.com/topics/manga) [`manga-translator`](https://github.com/topics/manga-translator) [`manhwa`](https://github.com/topics/manhwa) [`comics`](https://github.com/topics/comics) [`translation`](https://github.com/topics/translation) [`hindi`](https://github.com/topics/hindi) [`ocr`](https://github.com/topics/ocr) [`gemini`](https://github.com/topics/gemini) [`groq`](https://github.com/topics/groq) [`llm`](https://github.com/topics/llm) [`browser-extension`](https://github.com/topics/browser-extension) [`firefox-extension`](https://github.com/topics/firefox-extension) [`chrome-extension`](https://github.com/topics/chrome-extension) [`fastapi`](https://github.com/topics/fastapi) [`python`](https://github.com/topics/python) [`opencv`](https://github.com/topics/opencv)

**English** | [Hinglish](README.hinglish.md)

[Features](#features) · [How it works](#how-it-works) · [Installation](#installation) · [Usage](#usage) · [Configuration](#configuration) · [Troubleshooting](#troubleshooting)

</div>

---

## See the translations side by side

### 1. Sound effects and action text in real panels

These matching crops show two cries of pain and an action label outside a bubble. Some stylised impact lettering still goes untranslated.

| Original | Hindi output |
|---|---|
| [![UGH AH!](docs/sfx-hit-in.png)](docs/sfx-hit-in.png) | [![उफ़ आह!](docs/sfx-hit-out.png)](docs/sfx-hit-out.png) |
| [![UGH AH....](docs/sfx-cry-in.png)](docs/sfx-cry-in.png) | [![आह!](docs/sfx-cry-out.png)](docs/sfx-cry-out.png) |
| [![HUG](docs/sfx-hug-in.png)](docs/sfx-hug-in.png) | [![कसकर गले लगाना](docs/sfx-hug-out.png)](docs/sfx-hug-out.png) |

**DING → टिंग!** The Hindi lettering follows the original tilt, blue-to-red gradient and white outline.

| Original · DING | Hindi · टिंग! |
|:---:|:---:|
| [![DING](docs/sfx-ding-en.png)](docs/sfx-ding-en.png) | [![टिंग!](docs/sfx-ding-hi.png)](docs/sfx-ding-hi.png) |

**Watermark check in the source.** On the [saved webtoon strip](docs/webtoon-en.jpg), the old output put “धड़ाम!” over a site logo below the ship. The new filter excluded that logo before translation and kept all eight detected speech groups. The [saved output](docs/webtoon-hi.jpg) shows the original failure. See [how the check works](docs/ARCHITECTURE.md#sound-effects-and-site-credits).

### 2. One bubble cut across two images

**v2.18.0** — Choose **Translate missed text (draw a box)** in the popup or right-click menu, then drag around text the reader missed or read wrong. Only that part is translated and the result is saved with the page. The cache manager has a size limit (25 GB by default). When it is exceeded, the oldest pages go first and pages you corrected stay.

**v2.17.0** — Turn **Translate sound effects (SFX)** off in the popup to keep drawn sounds in the original language while dialogue and captions stay in Hindi. **Redo visible pages** translates what is on screen again. **Clear this chapter** deletes only the open chapter's saved Hindi, including corrections, and starts it again. Everyday Hindi replacements now also apply to lines containing words such as “लिए”, “इसलिए” and “चाहिए”.

**v2.16.6** — Hindi lettering now follows the original dialogue in connected bubbles and can reflow short final lines. The translator separates possible spelling variants from exact glossary matches. See the project references below for the ideas from Webtoon Translator and Manga Reader.

**v2.16.5** — Open **Manage translation cache** from the extension or offline library to check disk space, file counts and cache size by age. Preview an inclusive range of days since the last file update before permanently deleting cached translations and edits. This skips the Recycle Bin and keeps offline chapters. Bubble fitting also handles small outline gaps and leftover lettering.

**v2.16.4** — The renderer now detects more diffuse coloured halos. When you reopen an older editable page, it uses the saved original and Hindi lines to restore detected glow without another translation request.

**v2.16.3** — Hindi dialogue in dark bubbles can now retain the original coloured glow. The renderer samples each halo separately and uses lighter lettering with a soft fade.

**v2.16.2** — Bubble placement follows the original text when a detection includes white space outside the outline. The renderer protects outline corners and reserves room for handwritten asides.

**v2.16.1** — MangaFire loading indicators stay in their page corner while scrolling. Completed pages clear stale indicators and the progress layer no longer dims the artwork.

**v2.16.0** — Repeated sound effects, adaptive lettering and background repair, faster rendering for isolated effects, and selective dialogue checks. See the project references below for implementation details and benchmarks.

**v2.15.5** — Vertical sound effects get sideways OCR retries. The reader also checks repeated sounds and likely misread lettering before replacing it.

**v2.15.4** — Open SFX Studio from the extension to adjust size, weight, outlines and curves, then export a transparent PNG. Studio edits are separate from automatic page translation. Automatic lettering now follows curved edges where detected.

**v2.15.3** — Hindi sound effects stretch to fit the source lettering. Selected low-confidence sounds and unclear English captions get a limited OCR retry. Split bubbles can retry while other pages are loading.

**v2.15.2** — If the local server disconnects, an open reader tab pauses its queue and checks for recovery every 2–10 seconds. It resumes unfinished pages through normal cache checks. Keep the tab open and translation enabled.

**v2.15.1** — A page that times out after 75 seconds releases ready pages while it retries separately. Reconnecting wakes scheduled retries. An unreachable local server stops unnecessary image downloads during cache checks.

**v2.15.0** — The reader checks the local cache for the next two queued pages. Recently translated images can reappear immediately when a reader rebuilds a page or Firefox restores the tab from history.

**v2.14.0** — MangaFire continuous reading keeps translations on numbered pages. The server combines compatible waiting pages from the same chapter.

**v2.13.0** — If a neighbouring strip loads late, the reader can recheck a clipped page while keeping the current translation visible. Saved patches wait for the missing strip.

| English | Hindi |
|---|---|
| [![COOKED THIS crosses the red cut](docs/webtoon_before.png)](docs/webtoon_before.png) | [![रुको... ये तुमने बनाया है? मेरे लिए?](docs/webtoon_after.png)](docs/webtoon_after.png) |

The red line marks the cut in this demo. The reader joins both strips to read the question, then draws the Hindi back across the two images.

### 3. Difficult English in everyday Hindi

| English | Hindi |
|---|---|
| [![I dare not and a longer line about feeding a country](docs/dialogue-en.png)](docs/dialogue-en.png) | [![मेरी हिम्मत नहीं और पूरे देश का पेट भरने वाला संवाद](docs/dialogue-hi.png)](docs/dialogue-hi.png) |

Two saved translations shown in sample bubbles. Notice how “feed the country” becomes **पूरे देश का पेट भरना**.

### 4. A full page from a translation run

| English | Hindi |
|---|---|
| [![There’s a reason we came to the Doll Festival](docs/translation-en.jpg)](docs/translation-en.jpg) | [![हम डॉल फेस्टिवल में ऐसे ही नहीं आए हैं।](docs/translation-hi.jpg)](docs/translation-hi.jpg) |

In the middle panel, “There’s a reason” becomes **ऐसे ही नहीं आए हैं**. Select either page to enlarge it.

### 5. Fitting long lines inside oval bubbles

![Hindi lettering before and after](docs/oval-fitting.png)

Previous layout above, updated layout below. The centre example fits at 28 px instead of 24 px.

### 6. Matching Hindi verbs to the speaker

| English | Hindi |
|---|---|
| [![Two speakers in a demo scene](docs/demo_before.png)](docs/demo_before.png) | [![थक गई and छोड़ दूंगा](docs/demo_after.png)](docs/demo_after.png) |

In this demo, the girl says **थक गई** and the boy says **छोड़ दूंगा**.

[Full webtoon input](docs/webtoon-en.jpg) · [Hindi output](docs/webtoon-hi.jpg)

## Overview

Manga Translator replaces dialogue inside comic images with Hindi while you read. The extension finds pages and displays results. A Windows app handles OCR, translation, text removal, typesetting and saved pages.

### Offline library · v2.10.0

1. Load the entire chapter. Once translation finishes, click **Save chapter** in the popup. Keep the chapter tab open until saving completes.
2. Open **Offline library** or the [local reader](http://127.0.0.1:47391/library). Keep the Windows app running. Reading a saved chapter needs no internet connection.
3. Scroll continuously or use the arrow keys. **Continue reading** restores the page and your position within it. **Remove** deletes the offline copy and its reading history.

Only processed images present in the tab are saved. Readers that unload pages may produce incomplete saves. To include previously cached chapters, reopen and save them. Before uninstalling, quit the tray app and back up server/library/.

### What's new in v2.9.8

- **Reading order.** Up to eight pages can load in parallel. The extension shows results in queue order, starting at the top of the chapter.
- **Pages without text.** If the detector finds no text on a standalone page, the server remembers that result and skips OCR and translation. The popup counts these pages as checked.
- **Stalled pages.** While waiting for a normal URL request, the extension checks every eight seconds for a saved result. The first retry keeps the page's place. If it still fails, later pages can appear while retries continue.

## Features

### Edit Hindi dialogue

Right-click a translated image and choose **Edit Hindi translation**. Compare the detected source with the Hindi, change a line and choose **Save changes**. Clear a field to restore the original lettering. The local renderer redraws the page without an AI request.

Corrections stay in this PC’s translation cache across refreshes and restarts. Clearing the cache or explicitly retranslating can replace them. Save the chapter again to update an existing offline copy. Pages cached before this feature need **Translate this page again** once. Editing requires the updated server and extension and a page with an HTTP or HTTPS image URL.

### Reading and translation

- **Solid panels** — On flat light or dark panels, large titles can use the original lettering's RGB colors and gradients. A direct background fill avoids an extra inpainting model call. Low contrast or uncertain colors fall back to the regular renderer.

- **Dark textured panels** — For isolated bright colored titles, the renderer reuses the cleaned page within two pixels of detected strokes. Bright remnants or nearby highlights trigger the usual rendering path.
- **Multicolor sound effects** — Clear, upright SFX on solid backgrounds can retain gradients. Stroke thickness guides the choice of Bold or ExtraBold. Rotated SFX can also retain gradients on light or dark textures and on mixed artwork with a clear white outline. For leftover white shapes, cleanup blends nearby background colors and borrows fine texture from similar areas. Repaired details are approximate. Blurred or ambiguous effects keep the existing renderer.
- **Character voice** — Chapter memory keeps one short ordinary line per speaker and listener pair for up to 12 pairs. Up to three distinct examples can accompany the next translation request. A change in form of address drops the old example. Scene cues guide ambiguous English replies such as “Whatever.”
- **Dialogue continuity** — Unambiguous saved Hindi spellings and aliases link speakers and listeners across scripts within a series. Recent character records stay in memory. Selective review checks more first-person verbs, and common formal lines get conversational wording in ordinary dialogue.
- **Long strips** — Rotated and blurred dialogue uses a local image layer around the bubble. LaMa prepares contiguous model inputs to avoid extra full-size float copies.
- **Page cache** — Concurrent requests for the same saved page share a single page read. Up to 64 keys share a 64 MiB budget for encoded images and seam patches. Evicting a page from RAM leaves its disk copy intact.
- **Repeat processing** — Simultaneous identical redo requests in a chapter share one translation. A later redo still requests a fresh translation. Manga LaMa reuses up to 32 exact crop and mask matches in RAM (8 MiB of replacement pixels maximum). A failed model warm-up no longer skips the remaining startup checks.
- **Coloured outlines and clipped SFX** — If a white rim is incomplete, the renderer checks for a consistent contrasting band around at least three letter shapes. It can preserve light ink with a coloured outline, recover letters touching the top or bottom of a crop, and blend nearby grain into repaired areas. Uncertain cases use the existing fallback.
- **SFX colour and weight** — For distinct white outlines, the renderer measures rim width from the ink edge and samples vertical colour changes when strokes at the same height agree. After stretching, it can try one other font weight and keeps the closer stroke width. Uncertain gradients fall back to the per-letter palette.
- **Curved and split SFX** — The local English OCR retry can straighten a curved line against a consistent background. At a strip boundary, two aligned fragments can become one effect when they form a known sound and multiple OCR readings of the combined crop agree. The Hindi fallback now includes HOP, BURP, FLINCH, BZZT and MUMBLE.
- **Dialogue checks** — Right-click a newly translated page and choose **Edit Hindi translation** to see warnings for missing dialogue, English output, fit failures and possible overlaps. Light and dark bubbles are checked for surviving source strokes inside the OCR box, including clipped letters at strip edges. On near-white or near-black bubbles, a second cleanup pass can remove a row of at least three aligned letter shapes at the page edge. Isolated marks and coloured strokes are left for review. Shared bubbles divide overlapping space by distance to the source text centres. Fragmented English sound effects require a matching whole OCR reading on retry. These local checks use existing OCR and layout data. Review warnings before making corrections. Clearing a line deliberately restores its original text.
- **Irregular bubbles** — When a divider or notch blocks the center, the renderer also tries a wider part of the bubble. For very small boxes it compares line breaks before shrinking the complete Hindi text.
- **Gradient titles** — The server samples the original ink for bold Hindi lettering. On solid backgrounds, including saturated colors it can also match a consistent outline, glow or offset shadow up to six pixels wide. It samples the visible blended colors, so transparency is approximate. Unclear edges keep the default outline. To refresh a cached image, right-click it and select **Translate this page again**.

- **MangaFire continuous reader (extension 2.14.0)** — Turn translation on in a chapter. The extension queues numbered pages in order and keeps Hindi on each page container when the site removes its original image. A temporary background frame loads the same chapter to find offscreen pages. This can use extra bandwidth and affect site reading progress. If discovery stalls, use **Translate full chapter** to retry. Single-page mode is outside this feature.

- **Idioms and tone (development)** — The online translator gets scene-dependent hints for selected English phrases such as “Break a leg!” and “Yeah, right.” It also gets reminders about double negatives and conditional sentences. Two common word-for-word translation errors can trigger a targeted retry.

- **Short replies (development)** — For English replies like “I do”, the online translator gets a hint pointing to the preceding question. At the start of a batch it can use the last saved question from the same chapter. The hint adds no extra API request.

- **Character dialogue (development)** — A speaker can use आप with a mentor who replies with तुम. For supported English questions, online translation can recheck a mismatch in the existing retry batch. One unexpected line no longer changes an established form of address.

- **Korean sound effects (development)** — On English and Korean pages, the server can read 16 known Korean effects on artwork, including 저벅 → ठक! It checks up to three compact crops per strip. Uncertain reads keep the normal translation path.

- **Missed dialogue (development)** — If an English speech bubble has an outline but both text detection and page OCR miss the dialogue, local PaddleOCR can retry up to three crops per strip. Flat interiors are skipped.

- **Adaptive preloading** — The reader queues more pages as you scroll faster. Choose **Translate full chapter** in the popup to queue all detected pages immediately. The next chapter waits until you approach the end of this one.

- **Short replies** — When Gemini or Groq retries a line, it can see nearby accepted Hindi dialogue and who is speaking to whom. In a synthetic Gemini test, “Great.” became “बहुत बढ़िया!” after a match win and “वाह, कमाल है...” after missing the last bus. Results vary by scene and model.

- **Tilted English text** — For weak English bubble reads, PaddleOCR can straighten an individual line and try again. The original page coordinates stay unchanged. The reader keeps the first result if the second reading is less reliable or loses too many letters.

- **Faster repeat loads** — Simultaneous requests for identical image bytes share decoding and cache lookups when language and neighbouring strips match. Manual retranslation bypasses this shortcut.

- **Series glossary** — Gemini and Groq can reuse Hindi spellings for named powers, ranks, factions, artifacts and places. For example, if “Time Gate” was translated as “समय द्वार”, the reader can keep that name while “समय दो” in ordinary dialogue can still become “टाइम दो”. On consecutive numbered chapters, the speaker’s choice of आप, तुम or तू can carry through a chapter where the pair never meet.

- **Sound effects** — Standalone lettering such as “B O O M” and “KNOCK-KNOCK” can fall back to “धड़ाम!” and “खट खट!” when Hindi is missing. Tilted effects rotate before fitting so their outlines stay inside the artwork box.

- **Artwork protection** — When removing text from textured artwork, both cleanup passes limit changes to the detected lettering area plus a small margin. They also try to preserve thin dark and light strokes that cross the crop edge.

- **Hindi lettering** — The renderer measures the space available on each row of an irregular bubble. It tries to keep short words such as “है” with their phrase and adds line spacing where the lettering still fits.

- **Selective dialogue review** — Gemini and Groq can retry individual lines for missing text, reversed commands such as “Don’t go” → “जाओ”, first-person gender mismatches and a few overly formal phrases. Flagged lines share one retry batch.

- **Dialogue tone** — Respectful lines such as “आप चिंता न करें।” keep their wording. Relationship memory recognizes forms like आपको, तुम्हें and तुझसे for each speaker and listener.

| While reading | What happens |
|---|---|
| Open a chapter | Eligible images enter a top-to-bottom queue. The popup shows progress, retries and provider usage. |
| Read a webtoon | The server starts with up to 500 pixels on each side. If a detected bubble or sound effect crosses the join and reaches the crop edge, it can retry with up to 1,000 pixels from available strips. Only changed pixels are overlaid. |
| Compare dialogue | **Alt+O** switches between original images and Hindi. **Alt+T** toggles translation. |
| Reopen a chapter | The server checks saved URLs first, then checks image content on a miss. |
| Correct one page | Right-click the image and choose **Translate this page again** to request a fresh result. |
| Reach the end | If the reader exposes a next-chapter link, up to four images may be translated ahead of time. This can use API quota. |

## How it works

```mermaid
flowchart TD
    A["Browser · content.js"] --> B{"Recent image in tab?"}
    B -->|Yes| Z["Show Hindi page"]
    B -->|No| C["background.js · POST /translate"]
    C --> D{"URL or image cache hit?"}
    D -->|Yes| Z
    D -->|No| T{"Text detected after joining strips?"}
    T -->|No| N["Keep original and allow neighbour patches"]
    T -->|Yes| E["Run OCR and group dialogue"]
    E --> F["Translate dialogue"]
    E --> G["Remove original text"]
    F --> H["Fit Hindi text and compose patches"]
    G --> H
    H --> I["Save eligible results on PC"]
    I --> Z
```

[Detailed architecture](docs/ARCHITECTURE.md) covers browser retries, the HTTP interface, webtoon patches, provider selection and cache recovery.

### Saved pages

The current document remembers up to 40 recent image URLs. The local server keeps 20 recent cache entries in RAM and stores pages in `server/cache/` across restarts. New pages use lossless gzip compression. Older JSON files remain readable. Above the size limit in **Manage translation cache** (25 GB by default), the oldest pages are removed until the cache is 10% below it. Corrected pages stay. Back up the whole cache folder before uninstalling.

A different URL can reuse a page if its dimensions, RGB pixels, language choice and neighbour context match. A resized or recompressed image can miss. If a site replaces artwork at the same URL, request a fresh translation. Changing providers alone does not refresh saved pages.

## Installation

### Windows app

1. Download `MangaTranslator-Setup.exe` from [Releases](https://github.com/jitendra205saini/Manga-Translator/releases). Check the release version against this guide. For the current checkout, build with Inno Setup 6 using `installer\build.bat`.
2. Run setup on Windows 11. It installs Python and downloads models under `%LOCALAPPDATA%\Programs\Manga Translator`. Start **Manga Translator** from the Start menu.
3. In Firefox 128+, accept the signed add-on prompt or open `extension\manga-translator.xpi` from the installed folder. For Chrome or Edge, enable Developer mode on the extensions page and choose **Load unpacked** on the installed `extension` folder.
4. Open [local setup](http://127.0.0.1:47391/setup) for API keys. For English you can instead use the downloaded Local AI model. Grant site access if the popup asks.

The tray menu offers status, restart, logs and updates. Windows uninstall removes the app folder, including keys and saved pages. Remove the extension separately in the browser.

### Developer setup

Use Python 3.13 on Windows with the Python launcher. From the repository root, run these commands one at a time. Close the installed tray app first to free port 47391.

```bat
SETUP.bat
manga_env\Scripts\python.exe -m unittest discover -s tests
manga_env\Scripts\pythonw.exe server\tray.py
```

Use `SETUP.bat nllb` for optional NLLB support. If Windows OCR languages are missing, run `INSTALL_OCR_LANGUAGES.bat` as administrator. The source tree includes a signed Firefox package in `installer/signed/`. For temporary Firefox testing, load `extension/manifest.json` through `about:debugging`.

With Node.js installed, run `node --test tests/reader.test.cjs` from the repository root to simulate out-of-order replies, blank pages and timeouts.

## Usage

Open a chapter, click the extension and switch it **ON**. Select **Always on for this site** to remember the site. Leave language on **Auto** or choose Japanese, Korean, Simplified Chinese, Traditional Chinese or English. Use the progress bar to see how many pages have finished.

## Configuration

| Control | Effect |
|---|---|
| Gemini and Groq | Enable configured cloud providers. Vision models can receive marked page images, dialogue and series context. |
| Local AI | Runs IndicTrans2 on this PC for English. With the usual provider order it follows Gemini and precedes Groq. |
| Translate sound effects (SFX) | Off keeps effects drawn outside speech bubbles untouched and skips their extra OCR passes. Each setting has its own saved pages. |
| Redo visible pages | Requests fresh translations for finished pages on screen. Uses AI requests when a cloud provider is on. |
| Translate missed text | Draw a box on a page. Overlapping text is replaced and other bubbles stay. Needs Gemini or Groq for lettering that local OCR cannot read. |
| Clear this chapter | Deletes saved Hindi for pages loaded in this tab after a second click. Other chapters and the offline library stay. |
| Fast mode | Prefers Gemini Flash-Lite models. |
| Backup translator | Optional English text API with a separate key. Successful results are saved. |
| `server/config.json` | See [example settings](server/config.example.json) for provider models, image size and batching. Defaults allow six compatible pages per batch and a 0.6-second wait. |

For local English translation, enable Local AI and disable Gemini, Groq and Backup. The website and model downloads still need connectivity. Keep API keys, logs and series memory private.

## Tech stack

- **Browser** · Manifest V3 JavaScript extension for Firefox, Chrome and Edge.
- **Server** · Python, FastAPI and Uvicorn on `127.0.0.1:47391`.
- **Image processing** · ONNX detection, Windows OCR, Japanese manga-ocr, Korean and Chinese PaddleOCR, manga-tuned LaMa and Devanagari fonts.
- **Translation** · Gemini, Groq, local IndicTrans2, optional English backup API and optional NLLB. Series memory helps with character names, gender and recent dialogue. Style, colour and bubble fitting depend on the original artwork and OCR.

## Troubleshooting

| Symptom | What to check |
|---|---|
| Server unavailable | Start the tray app and open [health](http://127.0.0.1:47391/health). Check `server/server.log` if startup fails. |
| Page stays untranslated | Grant site access and refresh the tab. If downloading fails, bring the entire image into the active tab for screenshot fallback. |
| Reopening seems slow | The extension still has to find and display saved pages. Check popup cache usage and `[cache] save fail` in the server log. Check available disk space and folder permissions. |
| Bad text or outdated page | Choose the correct language and right-click **Translate this page again**. Stylised lettering, very small bubbles and obscured text can still give poor results. |

## License

[MIT](LICENSE) covers the project code. See the [font licences](server/fonts/) and each model's own terms for third-party assets.

## Acknowledgements

- [Google Gemini](https://ai.google.dev/), [Groq](https://groq.com/) and [Meta NLLB-200](https://huggingface.co/facebook/nllb-200-distilled-600M) for translation
- [Baloo 2](https://fonts.google.com/specimen/Baloo+2), [Kalam](https://fonts.google.com/specimen/Kalam), [Hind](https://fonts.google.com/specimen/Hind), [Yatra One](https://fonts.google.com/specimen/Yatra+One), [Rozha One](https://fonts.google.com/specimen/Rozha+One) and [Noto Sans Devanagari](https://fonts.google.com/noto/specimen/Noto+Sans+Devanagari) for the Hindi fonts
- [ogkalu/comic-text-and-bubble-detector](https://huggingface.co/ogkalu/comic-text-and-bubble-detector) for bubble and text detection
- [LaMa](https://github.com/advimman/lama), using the [manga-tuned ONNX model by ogkalu](https://huggingface.co/ogkalu/lama-manga-onnx-dynamic), for inpainting
- [comic-translate](https://github.com/ogkalu2/comic-translate) (Apache-2.0) for the text mask on artwork and the text colour detection, adapted in `inpaint.py` and `render.py`

### Project references

The table distinguishes design references, runtime dependencies and alternatives considered during research.

| Project | What we studied | Where it matters here |
|---|---|---|
| [Webtoon Translator](https://github.com/surya758/webtoon-translator/blob/main/src/render.js) | Following the source text into a bubble and comparing compact layouts | In `server/render.py`, the original text region selects the bubble body after a thin connection breaks. A short final word triggers up to two smaller layout attempts. Only a complete fit with fewer lines replaces the original. |
| [Manga Reader](https://github.com/deckyfx/manga-reader) · [glossary-related.ts](https://github.com/deckyfx/manga-reader/blob/HEAD/server/src/services/glossary-related.ts) | Separating related glossary entries from exact matches | In `server/llm.py`, English punctuation variants and Japanese kana variants can provide up to four optional hints within the existing 16-term budget. Conflicting hints are suppressed. Both adaptations are independent implementations. |
| [Warp.js](https://github.com/benjamminf/warpjs) | Transforming lettering with geometry | Our OpenCV renderer stretches a shaped Hindi sound effect as one unit using the slope of the original lettering. |
| [SynthTIGER CurveLayout](https://github.com/clovaai/synthtiger/blob/master/synthtiger/components/layout/curve_layout.py) | Curved lettering | The renderer bends the entire shaped Hindi word so vowel marks move with the letters. |
| [ABCNet BezierAlign](https://github.com/aim-uofa/AdelaiDet/blob/master/adet/layers/bezier_align.py) | Mapping text between curved boundaries | Our OpenCV implementation estimates two quadratic curves from 3–12 outlined glyphs or 4–12 distinct letter shapes. Unclear shapes retain the existing stretch and tilt. No extra model is required. |
| [Manga Image Translator](https://github.com/zyddnys/manga-image-translator) | OCR thresholds and glossaries | Compare uncertain readings and keep character names consistent. A user-editable glossary is planned. |
| [BallonsTranslator](https://github.com/dmMaze/BallonsTranslator) | Editing individual text regions and styling | Per-bubble correction and re-rendering from saved original pixels in `extension/content.js` and `server/translator.py`. |
| [Koharu](https://github.com/koharu-rs/koharu) | Separate detection of sound effects and glyph masks | Evaluate missed effects and protect nearby artwork. |
| [COO](https://github.com/ku21fan/COO-Comic-Onomatopoeia) | Linking fragments of drawn sounds | Research for split SFX. Our current strip logic uses geometry. |
| [MTL Studio](https://github.com/yucarez/mtl-studio) | Page context, OCR correction and lettering | Compare page-level prompts and text fitting inside irregular bubbles. |
| [Mihon](https://github.com/mihonapp/mihon) | [Long-strip reader settings](https://mihon.app/docs/guides/reader-settings) | Reference for reading modes and spacing. |
| [Komga](https://github.com/gotson/komga) | [Continuous webtoon reading](https://komga.org/docs/guides/webreader-divina/) | Inspired the offline reader’s continuous vertical layout. |
| [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) · [monkt ONNX](https://huggingface.co/monkt/paddleocr-onnx) | English, Korean and Chinese OCR | `paddle_ocr.py` batches tilted and sideways English crops. `translator.py` checks agreement across readings. |
| [Manga OCR](https://github.com/kha-white/manga-ocr) · [ONNX](https://huggingface.co/l0wgear/manga-ocr-2025-onnx) | Japanese lettering | `mangaocr.py` reads Japanese text regions using the ONNX conversion. |
| [Baloo 2](https://github.com/EkType/Baloo2) · [Google Fonts](https://github.com/google/fonts) · [Noto](https://github.com/notofonts/notofonts.github.io) | Devanagari fonts | `download_assets.py` fetches fonts. `render.py` selects available weights and fallback fonts. |
| [OpenCV](https://github.com/opencv/opencv) · [Pillow](https://github.com/python-pillow/Pillow) | Image processing | Stroke measurement, masks, inpainting and remapping in OpenCV. Hindi text layout and compositing in Pillow. |
| [IndicTrans2](https://github.com/AI4Bharat/IndicTrans2) · [CTranslate2](https://github.com/OpenNMT/CTranslate2) · [model files](https://huggingface.co/jitendra25/subsaathi-models) | Local translation | `indictrans.py` runs English → Hindi locally using the converted 200M model. |
| [comic-text-detector](https://github.com/dmMaze/comic-text-detector) · [OnnxOCR](https://github.com/elecmonkey/OnnxOCR) · [Magi](https://github.com/ragavsachdeva/magi) | Alternatives evaluated in research notes | Pixel masks, multilingual OCR and character attribution respectively. These three packages are outside the installed pipeline. |
| [MangoTL](https://github.com/gpdir16/MangoTL) · [NekoTranslate](https://github.com/thenekodev/nekotranslate-browser-extension) · [ComicTL](https://github.com/kiuyha/ComicTL) | Browser translation survey | Extension/server architecture, in-page translation and alternative reader workflows respectively. Comparison only. |

### SFX and dialogue changes in this checkout · v2.16.0

- **Detection** — In `translator.py`, `_recover_repeats` checks weak boxes against the size and OCR of a confirmed sound. Matched widths help reconstruct partial boxes. Each occurrence gets its own Hindi beat. This step allows up to five additional crop checks per page.
- **Lettering** — In `render.py`, `_rim_style` measures strokes and white borders. `_outlined_gradient` samples grey or coloured ink. Curve fitting accepts 3–12 clearly outlined glyphs or 4–12 shapes in the general path. Uncertain curves fall back to tilt and stretch.
- **Artwork** — The renderer repairs lettering and rims at source resolution, preserving texture outside the mask. SFX Studio provides separate manual PNG export.
- **Dialogue** — `llm.py` checks short replies, pauses and spelling against known names. Unrelated lines with identical long translations, copied English clauses and unread bubbles can trigger a selective retry. Blank OCR needs visual evidence of lettering and a vision provider.
- **Speed** — Isolated repeated sounds with a known Hindi translation can use a single finished tile. Failed tiles and changed text use normal cleanup. Pages containing only locally resolved effects skip the translation API.

On two local samples, median cleanup + rendering time after warm-up (three runs, repair cache cleared each run) fell from 2,236 to 724 ms for four TAT effects and from 1,797 to 64 ms for two TAK effects. Both outputs matched Phase 4 pixel-for-pixel. These timings exclude OCR, network requests and chapter loading.

See the [research notes and test plan](READING_RESEARCH.md) for the [COLING study on context](https://aclanthology.org/2025.coling-main.232/) and our Hindi evaluation criteria.

---

<div align="center">

Made by [jitendra205saini](https://github.com/jitendra205saini)

</div>

### Offline performance check

Run the command below from the repository in PowerShell. The report summarizes up to 124 recent completed page entries from the last 16 MiB of the installed log. These entries may span chapters. Provider calls can include retries or batches. Cleanup runs alongside translation, so the timings cannot be added. Replay samples six editable cache files in filesystem order using the checkout and local models. It skips live OCR, provider requests and debug image saves. Writes go to a temporary directory. Omit --replay 6 for log statistics alone.

    .\manga_env\Scripts\python.exe tools/page_performance.py "$env:LOCALAPPDATA\Programs\Manga Translator\server" --replay 6
