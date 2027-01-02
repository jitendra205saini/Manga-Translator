<div align="center">

<img src="extension/icons/icon128.png" width="110" alt="Manga Translator logo">

# Manga Translator

**Manga, manhwa aur comics ko browser mein hi natural, casual Hindi mein padho.**

Japanese · Korean · Chinese · English → हिन्दी

<a href="https://github.com/jitendra205saini/Manga-Translator/blob/main/server/version.txt"><img alt="version" src="https://img.shields.io/badge/version-v2.18.0-blue"></a>
<a href="https://www.python.org/downloads/"><img alt="python" src="https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white"></a>
<a href="https://github.com/jitendra205saini/Manga-Translator/blob/main/README.hinglish.md#installation"><img alt="platform" src="https://img.shields.io/badge/platform-Windows%2011-0078D6?logo=windows&logoColor=white"></a>
<a href="https://github.com/jitendra205saini/Manga-Translator/blob/main/README.hinglish.md#installation"><img alt="firefox" src="https://img.shields.io/badge/Firefox-supported-FF7139?logo=firefoxbrowser&logoColor=white"></a>
<a href="https://github.com/jitendra205saini/Manga-Translator/blob/main/README.hinglish.md#installation"><img alt="chrome" src="https://img.shields.io/badge/Chrome-supported-4285F4?logo=googlechrome&logoColor=white"></a>
<a href="https://github.com/jitendra205saini/Manga-Translator/blob/main/README.hinglish.md#tech-stack"><img alt="ai" src="https://img.shields.io/badge/AI-Gemini%20%7C%20Groq%20%7C%20IndicTrans2-8E75B2"></a>
<a href="https://github.com/jitendra205saini/Manga-Translator/blob/main/LICENSE"><img alt="license" src="https://img.shields.io/badge/license-MIT-green"></a>

[`manga`](https://github.com/topics/manga) [`manga-translator`](https://github.com/topics/manga-translator) [`manhwa`](https://github.com/topics/manhwa) [`comics`](https://github.com/topics/comics) [`translation`](https://github.com/topics/translation) [`hindi`](https://github.com/topics/hindi) [`ocr`](https://github.com/topics/ocr) [`gemini`](https://github.com/topics/gemini) [`groq`](https://github.com/topics/groq) [`llm`](https://github.com/topics/llm) [`browser-extension`](https://github.com/topics/browser-extension) [`firefox-extension`](https://github.com/topics/firefox-extension) [`chrome-extension`](https://github.com/topics/chrome-extension) [`fastapi`](https://github.com/topics/fastapi) [`python`](https://github.com/topics/python) [`opencv`](https://github.com/topics/opencv)

[English](README.md) | **Hinglish**

[Features](#features) · [Kaise kaam karta hai](#kaise-kaam-karta-hai) · [Installation](#installation) · [Use kaise karein](#use-kaise-karein) · [Configuration](#configuration) · [Troubleshooting](#troubleshooting)

</div>

---

## Pehle aur baad mein farq dekho

### 1. Asli panels mein awaaz aur action ka text

Pehle do examples mein dard ki awaaz hai. Teesre mein HUG bubble ke bahar likha hai. Kuch stylised SFX abhi bhi translate nahi hote.

| Original | Hindi output |
|---|---|
| [![UGH AH!](docs/sfx-hit-in.png)](docs/sfx-hit-in.png) | [![उफ़ आह!](docs/sfx-hit-out.png)](docs/sfx-hit-out.png) |
| [![UGH AH....](docs/sfx-cry-in.png)](docs/sfx-cry-in.png) | [![आह!](docs/sfx-cry-out.png)](docs/sfx-cry-out.png) |
| [![HUG](docs/sfx-hug-in.png)](docs/sfx-hug-in.png) | [![कसकर गले लगाना](docs/sfx-hug-out.png)](docs/sfx-hug-out.png) |

**DING → टिंग!** Hindi lettering mein original ka jhukaav, blue-to-red gradient aur white outline dekho.

| Original · DING | Hindi · टिंग! |
|:---:|:---:|
| [![DING](docs/sfx-ding-en.png)](docs/sfx-ding-en.png) | [![टिंग!](docs/sfx-ding-hi.png)](docs/sfx-ding-hi.png) |

**Development code mein watermark check.** [Saved webtoon strip](docs/webtoon-en.jpg) mein ship ke neeche site ke logo par galti se “धड़ाम!” likh gaya tha. Naye filter ne logo ko translation se bahar rakha aur saare 8 detected dialogue groups bachaye. [Purane output](docs/webtoon-hi.jpg) mein galti dekh sakte ho. [Filter kaise kaam karta hai](docs/ARCHITECTURE.md#sound-effects-and-site-credits).

### 2. Aadha bubble ek image mein, aadha agli mein

**v2.18.0** — Popup ya right-click menu se **Translate missed text (draw a box)** chuno aur chhoote ya galat padhe text par box banao. Sirf wahi hissa translate hota hai aur page ke saath save rehta hai. Cache manager mein ab size limit hai (shuru mein 25 GB). Limit paar hone par sabse purane pages hat-te hain, aapke sudhaare hue pages nahi.

**v2.17.0** — Popup mein **Translate sound effects (SFX)** band karo to art par bani awaazein original rehti hain, dialogue aur captions Hindi mein hi aate hain. **Redo visible pages** screen par dikh rahe pages dobara translate karta hai. **Clear this chapter** sirf khule chapter ki saved Hindi (aapke edits bhi) hatakar use naye sire se shuru karta hai. Bolchaal wale shabd ab “लिए”, “इसलिए” aur “चाहिए” wali lines par bhi lagte hain.

**v2.16.6** — Jude hue bubbles mein Hindi text original dialogue ki jagah follow karta hai. Chhoti last line ko dobara fit kar sakta hai. Glossary mein possible spellings aur exact matches alag hain. Neeche references mein Webtoon Translator aur Manga Reader ke ideas ki details hain.

**v2.16.5** — Extension ya offline library se **Manage translation cache** kholen. Disk space, file count aur age ke hisaab se cache size dekhen. Last update se din chunen aur preview dekhen. Permanent delete se selected translations aur edits Recycle Bin mein nahi jaate. Offline chapters safe rehte hain. Bubble ki outline mein gap ya bache hue letters hon to bhi text fitting improve hui hai.

**v2.16.4** — Ab halka aur phaila hua glow bhi detect hota hai. Purana editable page kholne par saved original aur Hindi lines se glow wapas lagta hai. Dobara translation request nahi jaati.

**v2.16.3** — Dark bubbles mein har dialogue ka glow original se alag measure hota hai. Hindi lettering patli hai aur glow dheere-dheere fade hota hai.

**v2.16.2** — Bade detection box mein bhi Hindi dialogue ko original bubble ke andar fit karne, outline bachane aur handwritten lines ke liye jagah rakhne mein sudhaar.

**v2.16.1** — MangaFire par scroll karte waqt loading indicator apne page ke corner mein rehta hai. Translation poora hote hi indicator hat jaata hai aur artwork par dark layer nahi aati.

**v2.16.0** — Repeated SFX ki pehchaan, original ke hisaab se lettering aur cleanup, isolated effects ka fast render aur dialogue checks. Neeche references aur speed tests dekho.

**v2.15.5** — Vertical SFX ko dono taraf ghumakar OCR retry hota hai. Repeat sounds aur galat padhe gaye letters bhi dobara check hote hain.

**v2.15.4** — Extension se SFX Studio kholo. Size, weight, outline aur curve adjust karke transparent PNG save karo. Studio edits automatic page translation se alag hain. Automatic SFX mein clear curved edges milne par Hindi lettering bhi mudti hai.

**v2.15.3** — Hindi SFX original lettering ke size mein fit hote hain. Kuch doubtful sounds aur unclear English captions par OCR retry hota hai. Split bubbles baaki pages load hote waqt bhi retry kar sakte hain.

**v2.15.2** — Local server disconnect ho toh reader queue pause hoti hai. Tab khula aur translation ON rakho. Har 2–10 seconds mein server check hota hai aur ready hone par baaki pages cache check ke saath resume hote hain.

**v2.15.1** — 75 seconds ke timeout ke baad ready pages dikh jaate hain aur failed page alag se retry hota hai. Internet wapas aane par pending retries resume hoti hain. Server offline ho toh cache check ke baad extra downloads rukte hain.

**v2.15.0** — Reader queue ke agle do pages ka local cache pehle check karta hai. Scroll ya Back par page dobara bane toh recent Hindi image busy queue ka wait kiye bina dikh sakti hai.

**v2.14.0** — MangaFire continuous mode mein Hindi numbered pages par rehti hai. Server same chapter ke compatible waiting pages ko saath translate karta hai.

**v2.13.0** — Agar pados ki strip der se load ho, toh pehle se dikh raha translation hataye bina reader kate hue bubble ko dobara check karta hai. Saved patch strip aane par lagta hai.

| Pehle · English | Baad mein · Hindi |
|---|---|
| [![COOKED THIS crosses the red cut](docs/webtoon_before.png)](docs/webtoon_before.png) | [![रुको... ये तुमने बनाया है? मेरे लिए?](docs/webtoon_after.png)](docs/webtoon_after.png) |

Demo mein laal line par **COOKED THIS?** kat raha hai. App dono images jodkar sawaal padhta hai, phir Hindi dono hisson par lagata hai.

### 3. Mushkil English se bolchaal ki Hindi

| Pehle · English | Baad mein · Hindi |
|---|---|
| [![I dare not and a longer line about feeding a country](docs/dialogue-en.png)](docs/dialogue-en.png) | [![मेरी हिम्मत नहीं और पूरे देश का पेट भरने वाला संवाद](docs/dialogue-hi.png)](docs/dialogue-hi.png) |

Ye do saved translations sample bubbles mein dikhaye hain. Dekho kaise “feed the country” ka matlab **पूरे देश का पेट भरना** bana.

### 4. Actual manga page ka Hindi output

| Pehle · English | Baad mein · Hindi |
|---|---|
| [![There’s a reason we came to the Doll Festival](docs/translation-en.jpg)](docs/translation-en.jpg) | [![हम डॉल फेस्टिवल में ऐसे ही नहीं आए हैं।](docs/translation-hi.jpg)](docs/translation-hi.jpg) |

Beech wale panel mein “There’s a reason” ko **ऐसे ही नहीं आए हैं** likha hai. Full size ke liye image par click karo.

### 5. Oval bubble mein lamba dialogue fit karna

![Hindi lettering before and after](docs/oval-fitting.png)

Upar purana layout aur neeche naya hai. Beech mein wahi dialogue 24 px se badhkar 28 px mein fit hua.

### 6. Bolne wale ke hisaab se Hindi verb

| Pehle · English | Baad mein · Hindi |
|---|---|
| [![Two speakers in a demo scene](docs/demo_before.png)](docs/demo_before.png) | [![थक गई and छोड़ दूंगा](docs/demo_after.png)](docs/demo_after.png) |

Is demo mein ladki **थक गई** aur ladka **छोड़ दूंगा** bolta hai.

[Poori English strip](docs/webtoon-en.jpg) · [Hindi output](docs/webtoon-hi.jpg)

## Overview

Manga Translator browser mein comic ki image par hi Hindi dialogue likhta hai. Extension pages dhoondhkar Hindi images dikhati hai. Windows app text padhta hai, translation karta hai, original text hataata hai aur Hindi page save karta hai.

### Offline library · v2.10.0

1. Chapter ke saare pages load hone do. Popup mein translation finish hone par **Save chapter** dabao. Save hone tak manga tab khula rakho.
2. **Offline library** kholo ya PC par [library](http://127.0.0.1:47391/library) use karo. Internet ke bina padhne ke liye local app chalu honi chahiye.
3. Seedha scroll karo ya arrow keys se page badlo. **Continue reading** se lambi strip mein bhi wahi jagah khulti hai jahan padhna chhoda tha. **Remove** se offline copy aur uski history hat jaati hai.

Sirf tab mein maujood processed images save hoti hain. Purani cache ko chapter mein jodne ke liye chapter dobara kholkar save karo. Uninstall se pehle tray app band karke server/library/ ka backup le lo.

### v2.9.8 mein kya badla

- **Reading order.** Ek saath 8 pages tak load ho sakte hain. Extension results chapter ke upar se neeche queue ke order mein dikhati hai.
- **Bina text wale pages.** Agar alag page par detector ko text nahi milta, toh server ye result yaad rakhta hai aur OCR aur translation skip karta hai. Popup aise pages ko bhi checked ginta hai.
- **Atke hue pages.** Normal URL request ka reply late ho toh extension har 8 second mein saved result check karti hai. Pehli retry mein page ki jagah bani rehti hai. Phir bhi fail ho toh baaki pages dikhte hain aur retry chalti rehti hai.

## Features

### Hindi dialogue edit karo

Translated image par right-click karke **Edit Hindi translation** chuno. Original text se Hindi compare karo, line sudhaaro aur **Save changes** dabao. Field khaali karne par us jagah original lettering wapas aa jaati hai. Edit ke liye AI call nahi lagti.

Corrections PC ke translation cache mein rehti hain aur refresh ya restart ke baad bhi milti hain. Cache clear karne ya dobara translate karne par edits hat sakti hain. Offline copy update karne ke liye chapter phir se save karo. Purane cached page ke liye ek baar **Translate this page again** chuno. Iske liye updated server, extension aur HTTP ya HTTPS image URL chahiye.

### Reading aur translation

- **Solid panels** — Flat light aur dark backgrounds par bade titles ke rang original lettering se liye jaate hain. Background seedha fill hota hai, isliye extra AI cleanup call nahi lagti. Contrast kam ho ya color clear na ho toh regular rendering rehti hai.

- **Dark textured panels** — Alag se dikhne wale bright colored titles ke liye renderer letters ke 2 pixels tak pehle se cleaned page use karta hai. Agar bright text bacha ho ya paas mein highlights hon toh regular rendering rehti hai.
- **Multicolor SFX** — Plain background par seedhe aur clear SFX ke gradient ko Hindi mein bhi rakh sakte hain. Original strokes ki motai se Bold ya ExtraBold select hota hai. Tilted SFX mein bhi light ya dark texture aur clear white outline wale mixed artwork par gradient match ho sakta hai. Bachi hui safed shapes ko hatate waqt aas-paas ke rang aur milti-julti texture use hoti hai. Chhupe hue details ka exact match guaranteed nahi hai. Blurred ya unclear SFX ki rendering pehle jaisi rehti hai.
- **Bolne ka andaaz** — Chapter memory mein 12 speaker-listener jodiyon tak ka ek-ek normal dialogue save hota hai. Agli translation request mein zyada se zyada 3 alag examples jaate hain. Aap/tum badalne par purana example hat jaata hai. Ambiguous English replies mein scene ke emotion ka dhyan rakhne ke hints milte hain.
- **Dialogue continuity** — Ek hi series mein saved Hindi aur English naam ka clear match ho toh speaker aur listener ki pehchaan bani rehti hai. Isse gender aur aap/tum ka review hota hai. Kuch formal lines ko normal dialogue mein bolchaal ki Hindi milti hai.
- **Long strips** — Tilted aur blurred dialogue ke liye bubble ke aas-paas ki layer hi process hoti hai. LaMa model ke input banate waqt extra float copies kam hoti hain.
- **Page cache** — Ek saved page ki simultaneous requests ke liye page file ek baar padhi jaati hai. RAM mein 64 keys tak encoded images aur seam patches ke liye 64 MiB share karti hain. RAM se page hatne par disk copy safe rehti hai.
- **Repeat processing** — Ek hi chapter mein same settings ke saath ek hi waqt par do identical redo requests aayein toh translation ek baar hoti hai. Baad mein redo karoge toh fresh translation milegi. Manga LaMa same artwork aur mask ke 32 results tak RAM mein rakhta hai (replacement pixels ke liye maximum 8 MiB). Ek model ka startup fail ho toh baaki warm-up chalte hain.
- **Coloured outlines aur kate SFX** — White border adhura ho toh renderer kam se kam teen letter shapes ke around matching contrast check karta hai. Light ink ki coloured outline aur crop ke upar ya neeche kate letters handle kar sakta hai. Cleanup ke baad paas ka texture bhi use hota hai. Unclear cases mein pehle wala fallback rehta hai.
- **SFX colour aur weight** — Saaf white outline ki motai ink ke edge se measure hoti hai. Ek hi height par strokes ke colours match hon toh vertical gradient use hota hai. Stretch ke baad renderer ek aur font weight try kar sakta hai aur original ke kareeb wala rakhta hai. Gradient unclear ho toh har letter ke sampled colours use hote hain.
- **Curved aur split SFX** — Background ek jaisa ho toh English OCR retry curved lettering ko seedha karke bhi padhta hai. Do strips ke aligned tukde tabhi judte hain jab known SFX bane aur combined crop ki multiple OCR readings match karein. Hindi fallback mein HOP, BURP, FLINCH, BZZT aur MUMBLE bhi hain.
- **Dialogue checks** — Naye translated page par right-click karke **Edit Hindi translation** kholo. Missing dialogue, English output, fit na hone wali lines aur possible overlap ki warnings yahin dikhti hain. Light aur dark bubbles ke OCR area mein bache original letters check hote hain, page ke kate hue edges par bhi. Lagbhag white ya black bubble ke page edge par ek line mein kam se kam teen letter shapes milne par extra cleanup pass chalta hai. Akele marks aur coloured strokes ko ye pass chhod deta hai. Shared bubble mein overlap wali jagah original dialogue ke centres ke hisaab se bantti hai. Tukdon mein mile English SFX ko retry par ek matching poori OCR reading bhi chahiye. Warning dekhkar line check kar lo. Jaanbujhkar field clear karne par original text wapas aata hai.
- **Irregular bubbles** — Agar bubble ke beech mein jagah kam ho toh renderer doosra chauda hissa bhi try karta hai. Chhote boxes mein Hindi text ko shrink karne se pehle alag line breaks compare hote hain.
- **Gradient titles** — Bold Hindi titles ke rang original letters se liye jaate hain. Plain background par, chahe uska rang bright ho ya neutral, agar outline, glow ya shadow saaf dikhe toh renderer 6 pixels tak ka effect bhi match kar sakta hai. Transparency ka andaaza visible colors se lagta hai. Agar edges clear na hon toh default outline rehti hai. Cached image refresh karne ke liye right-click karke **Translate this page again** chunein.

- **MangaFire continuous reader (extension 2.14.0)** — Chapter mein translation on karte hi numbered pages order mein queue hote hain. Site original image hata de toh bhi Hindi page ke container par rehti hai. Offscreen pages dhoondhne ke liye wahi chapter temporary background frame mein khulta hai. Isse extra data lag sakta hai aur site ki reading progress badal sakti hai. Pages chhoot jaayen toh **Translate full chapter** se retry karein. Ye feature single-page mode ke liye nahi hai.

- **Idioms aur tone (development)** — “Break a leg!” aur “Yeah, right” jaise phrases ke liye online translator ko scene ka context dekhne ka hint milta hai. Double negatives aur conditional sentences ke liye bhi hints hain. Do idioms ka word-for-word translation dikhe toh us line ko dobara check kiya ja sakta hai.

- **Short replies (development)** — “I do” jaise English replies ke saath online translator ko pichhle sawaal ka hint milta hai. Batch ki shuruaat mein isi chapter ka aakhri saved sawaal kaam aa sakta hai. Iske liye extra API call nahi lagti.

- **Character dialogue (development)** — Mira agar Raj ko आप bolti hai aur Raj usse तुम, dono choices alag yaad rehti hain. Kuch English questions mein mismatch ho toh online translator us line ko existing retry mein check karta hai. Ek alag line se purani choice nahi badalti.

- **Korean SFX (development)** — English aur Korean pages ke artwork par 16 Korean sounds ki local Hindi mapping hai, jaise 저벅 → ठक! Har strip par maximum 3 compact crops check hote hain. Reading doubtful ho toh regular translation chalta hai.

- **Chhoota hua dialogue (development)** — English bubble ki outline mili par text detector aur page OCR dono se dialogue chhoot gaya toh local PaddleOCR har strip mein maximum 3 bubbles dobara padhta hai. Andar ek hi rang ho toh retry skip hoti hai.

- **Smart preloading** — Tez scroll karne par reader aur pages pehle se queue karta hai. Saare detected pages ek saath queue karne ke liye popup mein **Translate full chapter** dabao. Agle chapter ki loading tab shuru hoti hai jab tum is chapter ke end ke paas pahunchte ho.

- **Chhote replies** — Retry ke waqt Gemini ya Groq ko aas-paas ka Hindi dialogue aur kaun kisse baat kar raha hai, iska context milta hai. Do banaye hue scenes mein Gemini ne “Great.” ko match jeetne par “बहुत बढ़िया!” aur aakhri bus chhootne par “वाह, कमाल है...” likha. Result scene aur model par depend karta hai.

- **Tircha English text** — Agar bubble ka text saaf nahi padha gaya, toh PaddleOCR sirf tirchi line ko seedha karke dobara padh sakta hai. Page par text ki position wahi rehti hai. Agar doosri reading weak ho ya kaafi letters chhoot jaayen, toh pehli reading rakhi jaati hai.

- **Repeat loading** — Agar same image ki requests ek saath aati hain aur language aur aas-paas ki strips bhi same hain, toh image ek baar decode hoti hai. Manual retranslate par fresh processing hoti hai.

- **Series glossary** — Gemini aur Groq powers, ranks, groups, items aur jagahon ke Hindi naam yaad rakh sakte hain. Jaise “Time Gate” ka naam “समय द्वार” reh sakta hai, jabki normal dialogue mein “समय दो” ko “टाइम दो” likh sakte hain. Lagataar numbered chapters mein agar do characters ek chapter mein baat nahi karte, tab bhi unka आप, तुम ya तू yaad reh sakta hai.

- **Sound effects** — Hindi missing ho toh “B O O M” aur “KNOCK-KNOCK” jaise standalone effects ke liye “धड़ाम!” aur “खट खट!” mil sakte hain. Tirche effects ko pehle rotate karke box mein fit kiya jaata hai.

- **Artwork protection** — Textured artwork par text hatate waqt dono cleanup passes detected text ke aas-paas hi kaam karte hain. Crop ke kinare se aane wali patli dark aur light lines ko bachane ki bhi koshish hoti hai.

- **Hindi lettering** — Bubble ke andar har line ki jagah alag se maapi jaati hai. Renderer “है” jaise chhote shabd ko pichhle phrase ke saath rakhne ki koshish karta hai. Jagah ho toh lines ke beech gap bhi badhta hai.

- **Dialogue check** — Agar “Don’t go” ka “जाओ” ban gaya, text chhoot gaya, ya speaker ke gender se verb match nahi hua, toh Gemini aur Groq sirf flagged lines ko ek batch mein dobara try karte hain. Kuch zyada formal phrases bhi check hote hain.

- **Dialogue ka andaaz** — “आप चिंता न करें।” jaise polite dialogue ki wording bani rehti hai. Har speaker aur listener ki jodi ke liye आपको, तुम्हें aur तुझसे jaise forms bhi yaad rakhe jaate hain.

| Aap kya karte ho | App kya karta hai |
|---|---|
| Chapter kholte ho | Bade page images ko upar se neeche queue mein daalta hai. Popup mein progress, retries aur usage dikhta hai. |
| Webtoon padhte ho | Pehle dono taraf 500 px tak dekhta hai. Agar join ke paar jaata bubble ya SFX crop ke kinare tak dikhe, toh available strips se 1,000 px tak dobara check kar sakta hai. Sirf badle hue pixels padosi image par lagte hain. |
| Original dekhna hai | **Alt+O** se original aur Hindi badlo. **Alt+T** se translation on ya off karo. |
| Chapter dobara kholte ho | Pehle saved URL check hota hai. Page na mile toh image ka content check hota hai. |
| Ek page galat hai | Image par right-click karke **Translate this page again** chuno. |
| Chapter khatam hota hai | Agle chapter ka link mile toh uski 4 images tak pehle se translate ho sakti hain. Ismein API quota lag sakta hai. |

## Kaise kaam karta hai

```mermaid
flowchart TD
    A["Browser · content.js"] --> B{"Tab mein recent image mili?"}
    B -->|Haan| Z["Hindi page dikhao"]
    B -->|Nahi| C["background.js · POST /translate"]
    C --> D{"URL ya image cache mein mili?"}
    D -->|Haan| Z
    D -->|Nahi| T{"Strips jodne ke baad text mila?"}
    T -->|Nahi| N["Original rakho aur padosi strip ke patches lagne do"]
    T -->|Haan| E["OCR se dialogue padho aur group karo"]
    E --> F["Dialogue translate karo"]
    E --> G["Original text hatao"]
    F --> H["Hindi text fit karo aur patches banao"]
    G --> H
    H --> I["Successful results PC par save karo"]
    I --> Z
```

[Architecture guide](docs/ARCHITECTURE.md) mein browser retries, HTTP requests, webtoon patches, provider selection aur cache recovery ke diagrams aur details hain.

### Saved pages

Current document mein 40 recent image URLs tak yaad rehte hain. Server RAM mein 20 recent cache entries rakhta hai. PC restart ke baad bhi `server/cache/` se pages mil sakte hain. Naye pages lossless gzip mein save hote hain. Purani JSON files bhi padhi ja sakti hain. **Manage translation cache** mein size limit hai (shuru mein 25 GB). Limit paar hone par purane pages hat-te hain jab tak cache limit se 10% neeche na aa jaaye. Aapke sudhaare hue pages nahi hat-te. Uninstall se pehle poore cache folder ka backup le lo.

URL badalne par bhi dimensions, RGB pixels, language choice aur aas-paas ke strips match hon toh saved page mil sakta hai. Resize ya compression se pixels badle toh dobara translation lag sakti hai. Same URL par site ne image badal di ho toh right-click se fresh translation lo. Sirf provider badalne se saved result nahi badalta.

## Installation

### Windows app

1. [Releases](https://github.com/jitendra205saini/Manga-Translator/releases) se `MangaTranslator-Setup.exe` download karo. Release ka version check kar lena. Current code ka installer banane ke liye Inno Setup 6 ke saath `installer\build.bat` chalao.
2. Windows 11 par setup chalao. Python aur models `%LOCALAPPDATA%\Programs\Manga Translator` mein install hote hain. Start menu se **Manga Translator** kholo.
3. Firefox 128+ par signed add-on ka prompt accept karo ya installed folder se `extension\manga-translator.xpi` kholo. Chrome ya Edge ke extensions page par Developer mode on karo. **Load unpacked** se installed `extension` folder chuno.
4. API keys ke liye [local setup](http://127.0.0.1:47391/setup) kholo. English ke liye downloaded Local AI model bhi use kar sakte ho. Popup site access maange toh allow karo.

Tray menu se status, restart, logs aur updates milte hain. Windows uninstall app folder ke saath keys aur saved pages bhi hata deta hai. Browser se extension alag remove karo.

### Developer setup

Windows par Python 3.13 aur Python launcher chahiye. Installed tray app pehle band karo taaki port 47391 free rahe. Repository root se ye commands ek-ek karke chalao.

```bat
SETUP.bat
manga_env\Scripts\python.exe -m unittest discover -s tests
manga_env\Scripts\pythonw.exe server\tray.py
```

Optional NLLB ke liye `SETUP.bat nllb` chalao. Windows OCR ki languages missing hon toh `INSTALL_OCR_LANGUAGES.bat` administrator ke taur par chalao. Source mein signed Firefox package `installer/signed/` mein hai. Temporary Firefox testing ke liye `about:debugging` se `extension/manifest.json` load karo.

Node.js installed ho toh repository root se `node --test tests/reader.test.cjs` chalao. Ye tests ulte order mein aaye replies, bina text wale pages aur timeouts simulate karte hain.

## Use kaise karein

Chapter kholo aur extension **ON** karo. Site yaad rakhne ke liye **Always on for this site** chuno. Language **Auto** rehne do ya Japanese, Korean, Simplified Chinese, Traditional Chinese ya English chuno. Popup ka progress bar batata hai ki kitne pages complete hue.

## Configuration

| Control | Kya karta hai |
|---|---|
| Gemini aur Groq | Configured cloud providers chalaate hain. Vision models ko marked page images, dialogue aur series context bheja ja sakta hai. |
| Local AI | PC par IndicTrans2 se English translate karta hai. Normal order mein Gemini ke baad aur Groq se pehle aata hai. |
| Translate sound effects (SFX) | Band karne par bubble ke bahar bani awaazein original rehti hain aur unka extra OCR nahi chalta. Dono settings ke pages alag save hote hain. |
| Redo visible pages | Screen par dikh rahe pages ka naya translation. Cloud AI on ho to requests lagti hain. |
| Translate missed text | Page par box banao. Us jagah ka purana text badal jaata hai, baaki bubbles waise hi rehte hain. Jo lettering local OCR na padh paaye uske liye Gemini ya Groq on rakho. |
| Clear this chapter | Doosre click ke baad is tab mein load hue pages ki saved Hindi hatata hai. Baaki chapters aur offline library safe rehte hain. |
| Fast mode | Gemini Flash-Lite models pehle try karta hai. |
| Backup translator | English text ke liye alag API key wali web service. Successful results save hote hain. |
| `server/config.json` | Models, image size aur batching ke liye [example settings](server/config.example.json) dekho. Default batch mein 6 compatible pages tak aur 0.6 second ka wait hai. |

English translation PC par rakhne ke liye Local AI on karo aur Gemini, Groq aur Backup off karo. Website kholne aur models download karne ke liye internet chahiye. Keys, logs aur series memory private rakho.

## Tech stack

- **Browser** · Firefox, Chrome aur Edge ke liye Manifest V3 JavaScript extension.
- **Server** · Python, FastAPI aur Uvicorn `127.0.0.1:47391` par chalte hain.
- **Image processing** · ONNX detection, Windows OCR, Japanese manga-ocr, Korean aur Chinese PaddleOCR, manga-tuned LaMa aur Devanagari fonts.
- **Translation** · Gemini, Groq, local IndicTrans2, optional English backup API aur optional NLLB. Series memory se character names, gender aur pichhle dialogue ka context milta hai. Font style, colour aur bubble fitting original artwork aur OCR par depend karte hain.

## Troubleshooting

| Dikkat | Kya check karein |
|---|---|
| Server nahi mil raha | Tray app chalao aur [health](http://127.0.0.1:47391/health) kholo. Startup fail ho toh `server/server.log` dekho. |
| Image translate nahi hui | Site access allow karke tab refresh karo. Download fail ho toh screenshot fallback ke liye poori image active tab mein dikhao. |
| Back karne par time lagta hai | Saved images ko bhi extension dhoondhkar lagati hai. Popup mein cache usage aur log mein `[cache] save fail` check karo. Disk space aur folder permissions dekho. |
| Galat Hindi ya purana page | Sahi language chun kar right-click se **Translate this page again** karo. Stylized text, chhote bubbles aur dhake hue letters mein OCR galat ho sakta hai. |

## License

Project code [MIT](LICENSE) ke under hai. [Fonts ke licences](server/fonts/) aur downloaded models ki apni terms alag se dekho.

## Acknowledgements

- Translation ke liye [Google Gemini](https://ai.google.dev/), [Groq](https://groq.com/) aur [Meta NLLB-200](https://huggingface.co/facebook/nllb-200-distilled-600M)
- Hindi fonts ke liye [Baloo 2](https://fonts.google.com/specimen/Baloo+2), [Kalam](https://fonts.google.com/specimen/Kalam), [Hind](https://fonts.google.com/specimen/Hind), [Yatra One](https://fonts.google.com/specimen/Yatra+One), [Rozha One](https://fonts.google.com/specimen/Rozha+One) aur [Noto Sans Devanagari](https://fonts.google.com/noto/specimen/Noto+Sans+Devanagari)
- Bubble aur text pehchanne ke liye [ogkalu/comic-text-and-bubble-detector](https://huggingface.co/ogkalu/comic-text-and-bubble-detector)
- Inpainting ke liye [LaMa](https://github.com/advimman/lama), [ogkalu ka manga par tuned ONNX model](https://huggingface.co/ogkalu/lama-manga-onnx-dynamic)
- Art par text ka mask aur text ka rang pakadne ka tarika [comic-translate](https://github.com/ogkalu2/comic-translate) (Apache-2.0) se, `inpaint.py` aur `render.py` mein

### Kis project se kya seekha

Neeche design references, actual dependencies aur research mein compare kiye alternatives diye hain. Har row mein project ka role bataya hai.

| Project | Kya dekha | Hamare project mein iska use |
|---|---|---|
| [Webtoon Translator](https://github.com/surya758/webtoon-translator/blob/main/src/render.js) | Original text ki jagah se bubble pehchanna aur compact layout chunna | `server/render.py` mein patla connection alag hone par original dialogue wala hissa chunta hai. Aakhri line mein akela chhota word ho toh do chhote font sizes tak try karta hai. Poora text kam lines mein fit hone par hi layout badalta hai. |
| [Manga Reader](https://github.com/deckyfx/manga-reader) · [glossary-related.ts](https://github.com/deckyfx/manga-reader/blob/HEAD/server/src/services/glossary-related.ts) | Exact aur possible glossary matches alag rakhna | `server/llm.py` mein English punctuation aur Japanese kana ke liye 16 terms ke andar 4 tak optional hints milte hain. Conflicting hints skip hote hain. Dono features ka code humne alag se likha hai. |
| [Warp.js](https://github.com/benjamminf/warpjs) | Text ki shape badalne ka idea | OpenCV renderer original SFX ka jhukaav dekhkar poore Hindi word ko matraon ke saath stretch karta hai. |
| [SynthTIGER CurveLayout](https://github.com/clovaai/synthtiger/blob/master/synthtiger/components/layout/curve_layout.py) | Curved lettering | Renderer poore Hindi word ko ek saath modta hai taaki matraen letters ke saath rahen. |
| [ABCNet BezierAlign](https://github.com/aim-uofa/AdelaiDet/blob/master/adet/layers/bezier_align.py) | Do curves ke beech text fit karna | OpenCV se 3–12 outlined ya 4–12 alag letter shapes ke upar aur neeche ke curves estimate hote hain. Shape clear na ho toh pehle wala stretch aur tilt rehta hai. Extra model ki zaroorat nahi hai. |
| [Manga Image Translator](https://github.com/zyddnys/manga-image-translator) | OCR thresholds aur glossary | Doubtful readings compare karna aur naam consistent rakhna. Custom glossary abhi planned hai. |
| [BallonsTranslator](https://github.com/dmMaze/BallonsTranslator) | Ek bubble ka text aur style edit karna | `extension/content.js` aur `server/translator.py` mein per-bubble correction aur saved original se re-render. |
| [Koharu](https://github.com/koharu-rs/koharu) | SFX alag detect karna aur aksharon ka mask banana | Missed SFX aur aas-paas ki artwork bachane ke liye research. |
| [COO](https://github.com/ku21fan/COO-Comic-Onomatopoeia) | Bikhre hue sound effects ke tukde jodna | Kate SFX par research. Abhi hum position aur overlap se strips jodte hain. |
| [MTL Studio](https://github.com/yucarez/mtl-studio) | Page ka context, OCR correction aur lettering | Poore page ka prompt aur alag shapes ke bubbles mein text fitting compare karna. |
| [Mihon](https://github.com/mihonapp/mihon) | [Long-strip settings](https://mihon.app/docs/guides/reader-settings) | Reading mode aur pages ke beech ki spacing ke liye reference. |
| [Komga](https://github.com/gotson/komga) | [Continuous webtoon reading](https://komga.org/docs/guides/webreader-divina/) | Offline reader mein continuous scrolling ke liye reference. |
| [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) · [monkt ONNX](https://huggingface.co/monkt/paddleocr-onnx) | English, Korean aur Chinese OCR | `paddle_ocr.py` tirchhe aur sideways English crops ek batch mein padhta hai. `translator.py` readings ka match check karta hai. |
| [Manga OCR](https://github.com/kha-white/manga-ocr) · [ONNX](https://huggingface.co/l0wgear/manga-ocr-2025-onnx) | Japanese lettering | `mangaocr.py` Japanese text regions ko ONNX model se padhta hai. |
| [Baloo 2](https://github.com/EkType/Baloo2) · [Google Fonts](https://github.com/google/fonts) · [Noto](https://github.com/notofonts/notofonts.github.io) | Devanagari fonts | `download_assets.py` fonts laata hai. `render.py` available weight aur fallback font chunta hai. |
| [OpenCV](https://github.com/opencv/opencv) · [Pillow](https://github.com/python-pillow/Pillow) | Image processing | OpenCV se stroke measurement, mask, cleanup aur warp. Pillow se Hindi text layout aur layers jodna. |
| [IndicTrans2](https://github.com/AI4Bharat/IndicTrans2) · [CTranslate2](https://github.com/OpenNMT/CTranslate2) · [model files](https://huggingface.co/jitendra25/subsaathi-models) | Local translation | `indictrans.py` converted 200M model se English → Hindi offline chalata hai. |
| [comic-text-detector](https://github.com/dmMaze/comic-text-detector) · [OnnxOCR](https://github.com/elecmonkey/OnnxOCR) · [Magi](https://github.com/ragavsachdeva/magi) | Research ke alternatives | Isi order mein pixel masks, multilingual OCR aur speaker pehchaan compare kiye. Ye teen packages install nahi hote. |
| [MangoTL](https://github.com/gpdir16/MangoTL) · [NekoTranslate](https://github.com/thenekodev/nekotranslate-browser-extension) · [ComicTL](https://github.com/kiuyha/ComicTL) | Browser translation survey | Isi order mein extension/server design, page par translation aur doosre reader workflows dekhe. Sirf comparison ke liye. |

### SFX aur dialogue mein apne changes · v2.16.0

- **Pehchaan** — `translator.py` mein `_recover_repeats` ek confirmed SFX ki size aur OCR se baaki weak boxes check karta hai. Adhoore box ki width matched letters se estimate hoti hai. Har effect ka apna Hindi beat hai. Page par maximum 5 extra crop checks is step ke liye hain.
- **Font aur colour** — `render.py` mein `_rim_style` original stroke aur safed border naapta hai. `_outlined_gradient` grey ya coloured ink se gradient banata hai. Clear border wale 3–12 letters par curve try hota hai. Baaki cases mein 4–12 shapes chahiye. Shape doubtful ho toh tilt aur stretch use hote hain.
- **Artwork** — Original resolution par letter aur border ke neeche ka hissa repair hota hai. Paas ki texture bachane ke liye poora patch blur nahi hota. SFX Studio mein manual PNG export alag hai.
- **Dialogue** — `llm.py` short replies, pauses aur known names ki spelling check karta hai. Alag lines ka same lamba translation, copied English aur unread bubble par selective retry ho sakta hai. Blank OCR ke liye image aur letters ke signs zaroori hain.
- **Speed** — Confirmed repeated SFX ka Hindi pehle se pata ho aur box alag ho toh tile ek baar banta hai. Tile fail ho ya text badle toh normal cleanup chalta hai. Sirf locally resolved sounds wale pages par translation API skip hoti hai.

Do local samples mein cleanup + render ka median (warm-up ke baad 3 runs, har baar repair cache clear) chaar TAT ke liye 2236 → 724 ms aur do TAK ke liye 1797 → 64 ms tha. Dono outputs Phase 4 se pixel-for-pixel match hue. Ismein OCR, network aur chapter loading ka time shaamil nahi hai.

[Research notes aur test plan](READING_RESEARCH.md) mein [context par COLING study](https://aclanthology.org/2025.coling-main.232/) aur Hindi quality check karne ka tareeka hai.

---

<div align="center">

Made by [jitendra205saini](https://github.com/jitendra205saini)

</div>

### Offline speed check

Repository folder se PowerShell mein ye command chalao. Log ki last 16 MiB mein se 124 recent page entries ka summary milega. Ye alag chapters ki ho sakti hain. Cleanup aur translation saath chalte hain, isliye timings ko jodna sahi nahi hai. Replay 6 cached pages par local models aur checkout ka code test karta hai. Live OCR aur provider calls skip hote hain. Test files temporary folder mein likhi jaati hain. Sirf log summary ke liye --replay 6 hata do.

    .\manga_env\Scripts\python.exe tools/page_performance.py "$env:LOCALAPPDATA\Programs\Manga Translator\server" --replay 6
