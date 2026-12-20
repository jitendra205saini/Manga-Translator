# Hindi manga reading experience

Review of v2.11.1 at d332530. These are proposed changes and acceptance tests. Code inspection identified risks, and the examples below are not a live-site benchmark.

## 1. Keep the right story on the right page

**First fix.** Read chapter A until prefetch starts, then open B and return to A. The reader should see the same dialogue, with no spoilers from B.

- [The content script](../extension/content.js) finds the next chapter URL in `prefetchNext` but sends only up to four image URLs. [The background worker](../extension/background.js) supplies the current tab URL to `handleTranslate`. [The translator](../server/llm.py) uses that URL for chapter memory. Consequently a successful request for B can write dialogue into A.
- Pass the final same-origin chapter URL through prefetch, reject redirects outside the reader origin, and cancel stale work after navigation. Keep speculative translations separate from confirmed reading history. Avoid guessing page order from network completion.
- A prefetched page also lacks neighbouring strips. The URL lookup in [translator.py](../server/translator.py) uses image URL, language and cache version. A successful image without a spill can bypass neighbour collection when the chapter opens. Store whether each edge was checked. Reuse complete results, and recheck incomplete edges when the missing neighbour arrives. Keep the old image visible until its replacement is ready.
- Test A → B → Back with a recurring image, a delayed first page, a split bubble on B's first boundary and an expired image URL. Verify A's memory is unchanged, the split text appears exactly once, and reopening a complete cached page makes no provider call.

## 2. Stop invented effects and protect the artwork

The [saved input](webtoon-en.jpg) and [output](webtoon-hi.jpg) show a false “धड़ाम!” near the small site label below the ship. Large red impact lettering farther down remains untranslated. Treat false additions and missed effects as separate errors.

- Separate speech, captions, action labels, drawn sounds and site credits. Keep HUG in the action category. Use repeated location, known site text and visual evidence together to flag watermarks. Do not discard every red word or every line near an edge.
- For ambiguous effects, retain the original and offer a local retry on the selected region. Keep the original mask and translated layer separate so an incorrect effect can be undone. When two neighbouring detections appear related, compare position, angle and OCR before joining.
- [COO](https://github.com/ku21fan/COO-Comic-Onomatopoeia) studies fragmented effects and links between pieces. [Koharu](https://github.com/koharu-rs/koharu) distinguishes sound effects and uses glyph masks. Evaluate these design ideas on English webtoons before considering new models. Their results do not establish Hindi quality.

## 3. Make Hindi sound like the character

- Build a small series glossary with separately editable names, titles and preferred forms of address. Keep user choices ahead of model guesses. Save corrections with the source text and region so changing one bubble does not rewrite the chapter.
- Compare existing context with a bounded prompt using just the current panel, nearby speech and approved names. Test speaker reversals, sarcasm, missing English words, idioms, and आप / तुम / तू. Keep recent dialogue out of earlier scenes on Back.
- [COLING 2025](https://aclanthology.org/2025.coling-main.232/) investigates visual context, translation unit size and cost. Its language pairs do not validate English-to-Hindi performance. [Manga Image Translator](https://github.com/zyddnys/manga-image-translator) documents glossary support and detection thresholds. [BallonsTranslator](https://github.com/dmMaze/BallonsTranslator/blob/dev/README.md) provides a reference for editable lettering.

## 4. Keep the reader in place

- [Offline reading](../server/library.html) currently swaps one image and scrolls to its top. Offer continuous vertical reading alongside that mode. Reserve page dimensions before loading. Save the page identifier and fractional position within it. Restore after layout, including on a different window width. [Komga](https://komga.org/docs/guides/webreader-divina/) and [Mihon](https://mihon.app/docs/guides/reader-settings) document long-strip reading options.
- [Chapter saving](../extension/content.js) enumerates current document images. A virtual reader can discard an earlier page before saving starts. Maintain a chapter ledger independent of DOM elements. Show missing indices when known, and show “completeness unknown” when the site provides no reliable total. Wait for outstanding seam composition before committing the offline copy.
- Keep visible output in page order. Give the next unread page priority over speculative work. Display a specific status for waiting on OCR, provider cooldown, retry and missing image. Offer a single-page retry without losing the reader's scroll position.

## How to decide whether it is better

Use the same consented local pages for baseline and candidate. Keep artwork, credentials and reading history out of benchmark commits. Start with 60 annotated cases, ten each for split bubbles, drawn effects, watermark or blank pages, difficult English, speaker changes and navigation. Include actual virtualised readers in the navigation set. Hold back half for a final check.

| Question | Measurement | Proposed release check |
|---|---|---|
| Did a page disappear? | Compare expected, displayed and saved page IDs after scroll, reload and Back | No missing or duplicated known pages |
| Did the reader wait longer? | Separate cold and warm runs. Measure first readable page and median and p95 wait at each next page | No increase in p95 wait on the same PC and provider |
| Did the app invent text? | Count false additions on blank art and watermarks separately from missed sound effects | No new false additions, fewer missed effects |
| Is the dialogue better? | Blind A/B by Hindi readers for meaning, speaker, tone and ease of reading. Allow ties | More wins than losses and no new meaning reversals |
| Did edits survive? | Reopen, switch chapters, restart, then reopen offline | Every saved correction and reading anchor restored |

Run at least three passes per configuration. Record model, device, cache state, provider calls and errors. Report raw counts alongside percentages. A fast mask benchmark alone cannot predict chapter reading time.
