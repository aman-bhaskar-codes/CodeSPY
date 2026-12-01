const { createHash } = require("node:crypto");
console.log(JSON.stringify({ node: process.versions.node.split(".")[0], sha: createHash("sha256").update("x").digest("hex").length }));
