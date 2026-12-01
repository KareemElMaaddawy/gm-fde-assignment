import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./style.css";

// No StrictMode: in development it mounts twice, and the room would connect twice.
const root = document.getElementById("root");
if (root) createRoot(root).render(<App />);
