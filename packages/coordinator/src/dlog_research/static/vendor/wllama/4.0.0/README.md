# wllama 4.0.0 (vendored)

`index.js` and `wllama.wasm` are `esm/index.js` and `esm/wasm/wllama.wasm` of the npm package
`@wllama/wllama@4.0.0` (llama.cpp compiled to WebAssembly; MIT, see `LICENSE`). Used when a
browser has no usable GPU, so the in-tab model runs on the CPU. The GGUF model is fetched by the
visitor's browser from Hugging Face only after they press start.
