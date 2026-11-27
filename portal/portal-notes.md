# Portal Evaluation Log

- **Site:** https://portal.usemoss.dev (onboarding flow and dashboard)
- **Dates:** Nov 25-26, 2026
- **Environment:** Windows 11, Google Chrome, tested from Nigeria, network throttling off. DevTools was open in responsive mode (1028x789, 75%) for the DevTools-timed runs.
- **Path taken:** onboarding screen, then "Just exploring? See Moss in action". The progress bar showed 6 segments on the first screen and 4 on the later ones.
- **Method:** stopwatch for end-to-end times (human-timed, approximate); Chrome DevTools for network, headers, console and storage.

## 1. Load timings

Tables A and B are separate page loads. Numbers from different tables are not paired.

**A. Stopwatch, from pressing refresh until the first search result appeared** (includes page load)

| Run | Cache | Time |
| --- | --- | --- |
| 1 | Cold (DevTools "Disable cache" on) | ~66.4 s |
| 2 | Cold | ~45.5 s |
| 3 | Cold | ~48.0 s |
| 4 | Warm (cache enabled) | ~42.1 s |
| 5 | Warm | ~41.4 s |

Caching saved about 3-25 s (most runs under 10 s). Most of the wait remained with files cached.

**B. DevTools, document request `onboarding` (6.7 kB), "Waiting for server response"**

| Load | Cache | Wait | Notes |
| --- | --- | --- | --- |
| 1 | Cold | 9.98 s | content download 145 ms |
| 2 | Cold | 10.05 s | content download 158 ms, ~8 MB transferred |
| 3 | Cold | 0.98 s | ~8 MB transferred |
| 4 | Cold | 1.64 s | ~8 MB transferred |
| 5 | Warm | 1.24 s | ~646 kB transferred (page still loading when captured) |

The wait varied between about 1 s and 10 s for the same small document. Download time and queueing were small, so the time was spent waiting for the server. Cause unknown.

**C. Other observations**
- Chrome Performance panel (cache disabled): LCP was 4.72 s on one load and 23.56 s on another; CLS was 0. On the 23.56 s load the page stayed blank for roughly 20 s before the UI appeared.
- Cold load: about 8.0 MB transferred, 34.2 MB of resources, DOMContentLoaded 20.6 s (one run). Largest files: `ort-wasm-simd-threaded.jsep.wasm` 5.9 MB (14.79 s), `moss_wasm_bg` 1.1 MB (4.11 s), `index.moss` 156 kB, plus a `download?modelId=moss-min...` request (size not recorded).
- A long-lived event-stream request stays open for minutes, so DevTools "Finish" time (8-10 min) is not a load time.
- The Back button stopped responding for about 5 s once during a long first load. Not reproduced or measured.
- The onboarding screen shows only a spinner and gray placeholders while loading. The dashboard index page shows a three-step list (download the Moss SDK, load `product-search-context`, download the `moss-minilm` model), with the model step last.
- Not done: CPU profiling during the wait, so the cause of the ~40 s is not confirmed.

## 2. Offline and local execution
- After setup finished, I set DevTools Network throttling to **Offline** and ran searches. They still returned results, and the Network tab showed no requests for searches.
- The UI reports about 1.0 ms (sometimes "<1 ms") per query. This is the page's own timer, not independently measured.
- "waterproof hiking jacket": Waterproof Hiking Jacket 1.00, Softshell Hiking Jacket 0.90, Waterproof Hiking Daypack 0.86.
- "something to keep rain off on a trail": Waterproof Rain Pants 0.74, Waterproof Hiking Jacket 0.65, Waterproof Rain Poncho 0.56. This query shares words ("rain", "trail") with the results, so it is not a clean test of semantic search.
- Not tested: a query with no words in common with the documents.
- The scores are shown with no explanation of their scale.

## 3. Headers, console and storage
- `crossOriginIsolated` returned `false`.
- The `onboarding` document response had no `Cross-Origin-Opener-Policy` and no `Cross-Origin-Embedder-Policy` header.
- Chrome Issues panel: "SharedArrayBuffer usage is restricted to cross-origin isolated sites" (trigger: instantiation, warning) and "Deprecated feature used", both pointing at `2ieqxkr_ldbb4.js:2`, the script that loads Moss's WASM. Not tested: whether this limits threading or speed in the threaded ONNX runtime (`ort-wasm-simd-threaded.jsep.wasm`).
- The `[WindowMode]` console warning comes from a browser extension script, not from Moss.
- Application tab: nothing in IndexedDB or Cache Storage. OPFS not checked. Searches make no network requests, so the index and model appear to be held in memory after setup. Every refresh repeated the full setup.

## 4. Dashboard
- **Billing:** Developer plan, $10 sign-up credit, 1 project, 3 indexes per project, 25-page crawl limit.
- **Index page:** Documents 100, Storage 168.1 kB; search is loaded in the browser with the three-step list above.
- **Playground:** model selector (Fastlane 1), index selector, and a "Get code" button with Python, TypeScript and cURL tabs. The Python snippet ran as-is and returned a reply.
- **Analytics / Logs & Traces (last 24 h):** 53 requests, first token p50 95 ms and p95 107 ms, errors 0%, reply cache 43%. Error requests sent with a valid key (three 400s and two 403s, from `inference-api/errors_and_logs_audit.py`) did not appear in the logs and were not counted in the error rate, while the control request did.
- **Usage:** matched my credit balance ($9.98 after testing).
- Once during testing, `portal.usemoss.dev/onboarding` showed `ERR_CONNECTION_REFUSED` (three failed requests, about 3 s each). It cleared without any change from me. Cause unknown; not checked from a second network.

## 5. How to reproduce
1. Open https://portal.usemoss.dev/inference, sign up, choose "Just exploring? See Moss in action".
2. Start a stopwatch when you press refresh on the "Your Moss setup is ready" screen; stop when search results appear.
3. For cold runs, tick "Disable cache" in DevTools Network; for warm runs, leave it off.
4. Document timing: Network tab, filter "Doc", click `onboarding`, open the Timing tab.
5. Offline check: set Network throttling to Offline after setup finishes, then search.
6. Headers: Network, `onboarding`, Headers tab. Cross-origin isolation: type `crossOriginIsolated` at the Console prompt.