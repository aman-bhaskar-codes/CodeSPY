// Builds the CodeSPY product icon font from design/icons/product/*.svg (single-colour, 16 px grid).
// Writes frontend/src/vscode/theme/codespy-icons.woff and product-icons.json (icon id -> character).
// The build fails if an icon id the workbench needs has no SVG (the coverage list is checked in the
// spike's tests against the running workbench's registry).
import { createWriteStream, readdirSync, readFileSync, writeFileSync, createReadStream } from "node:fs";
import { basename, join } from "node:path";
import { Readable } from "node:stream";
import { SVGIcons2SVGFontStream } from "svgicons2svgfont";
import svg2ttf from "svg2ttf";
import ttf2woff from "ttf2woff";

const src = new URL("../../design/icons/product/", import.meta.url).pathname;
const out = new URL("../src/vscode/theme/", import.meta.url).pathname;
const names = readdirSync(src).filter((f) => f.endsWith(".svg")).sort();

const font = await new Promise((resolve, reject) => {
  let svg = "";
  const stream = new SVGIcons2SVGFontStream({ fontName: "codespy-icons", fontHeight: 1000, normalize: true, descent: 0 });
  stream.on("data", (d) => (svg += d.toString()));
  stream.on("end", () => resolve(svg));
  stream.on("error", reject);
  names.forEach((file, i) => {
    const glyph = Readable.from([readFileSync(join(src, file))]);
    glyph.metadata = { unicode: [String.fromCodePoint(0xe001 + i)], name: basename(file, ".svg") };
    stream.write(glyph);
  });
  stream.end();
});
const ttf = svg2ttf(font, {});
writeFileSync(join(out, "codespy-icons.woff"), Buffer.from(ttf2woff(new Uint8Array(ttf.buffer)).buffer));
const map = Object.fromEntries(names.map((f, i) => [basename(f, ".svg"), "\\" + (0xe001 + i).toString(16).toUpperCase()]));
writeFileSync(join(out, "product-icons.json"), JSON.stringify(map, null, 2) + "\n");
console.log(`built ${names.length} glyphs`);
