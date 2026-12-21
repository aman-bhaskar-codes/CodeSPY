# Built-in workflow guides

When local workflow routing is enabled, the agent can include one bundled guide for tracing a feature, building a starter, fixing a failing test, or verifying a session preview. The guides are versioned Markdown assets with pinned digests. The worker loads instructions only when the workflow matches and loads the preview guide only when the interactive tool is available.

The guides are advisory prompt context. The existing tool registry and approval policy control execution. The worker does not discover or execute repository-provided skill files. The preview prompt distinguishes the approved interactive tool from the script-disabled initial HTML observer.

The Workbench workflow card shows the selected skill when the worker prepares its instructions for the model. The card retains the skill in the session timeline and lists the available tools separately.

Local checks covered guide selection, digest mismatch rejection, browser tool argument validation, and existing prompt versions.
