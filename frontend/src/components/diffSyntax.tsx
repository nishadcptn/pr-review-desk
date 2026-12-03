import { createLowlight } from "lowlight";
import javascript from "highlight.js/lib/languages/javascript";
import json from "highlight.js/lib/languages/json";
import python from "highlight.js/lib/languages/python";
import typescript from "highlight.js/lib/languages/typescript";
import css from "highlight.js/lib/languages/css";
import xml from "highlight.js/lib/languages/xml";
import bash from "highlight.js/lib/languages/bash";
import yaml from "highlight.js/lib/languages/yaml";

const highlighter = createLowlight({ javascript, typescript, json, python, css, xml, bash, yaml });

const languageByExtension: Record<string, string> = {
  js: "javascript", jsx: "javascript", mjs: "javascript", cjs: "javascript",
  ts: "typescript", tsx: "typescript", py: "python", json: "json",
  css: "css", html: "xml", xml: "xml", svg: "xml",
  sh: "bash", bash: "bash", yml: "yaml", yaml: "yaml",
};

export function highlightDiffLine(path: string, line: string) {
  const extension = path.split(".").at(-1)?.toLowerCase() ?? "";
  if (!Object.hasOwn(languageByExtension, extension) || line.length > 400) return line;

  type Token = ReturnType<typeof highlighter.highlight>["children"][number];
  function renderToken(token: Token, index: number): React.ReactNode {
    if (token.type === "text") return token.value;
    if (token.type !== "element") return null;
    const classes = token.properties.className;
    return (
      <span key={index} className={Array.isArray(classes) ? classes.join(" ") : undefined}>
        {token.children.map(renderToken)}
      </span>
    );
  }

  return highlighter.highlight(languageByExtension[extension], line).children.map(renderToken);
}
