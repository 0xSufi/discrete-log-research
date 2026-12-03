// Runs the in-browser language model (WebLLM on WebGPU) off the main thread.
import { WebWorkerMLCEngineHandler } from "./vendor/web-llm/0.2.89/index.js";

const handler = new WebWorkerMLCEngineHandler();
self.onmessage = (message) => handler.onmessage(message);
