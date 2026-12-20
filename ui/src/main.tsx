import "./canvas";
import { render } from "@solidjs/web";
import { App } from "./App";
import "./styles.css";

// Links from before the router (#/backtest/…) still open their page.
if (location.hash.startsWith("#/")) history.replaceState(null, "", location.hash.slice(1));

render(() => <App />, document.getElementById("root")!);
