import { ExtensionHostKind } from "@codingame/monaco-vscode-extensions-service-override";
import { registerExtension } from "@codingame/monaco-vscode-api/extensions";
import * as vscode from "vscode";

/**
 * V6a trial: the CodeSPY agent as VS Code's own Chat participant. The handler streams a canned answer in
 * place of a CodeSPY agent session; the point is to find out which of the pieces the plan needs (default
 * participant, tool confirmation, chat edits with Keep and Undo) work from a main-thread built-in
 * extension, and which need API proposals.
 */
export function registerAgentParticipant() {
  const extension = registerExtension(
    {
      name: "agent",
      publisher: "codespy",
      version: "0.0.1",
      engines: { vscode: "*" },
      contributes: {
        chatParticipants: [
          {
            id: "codespy.agent",
            fullName: "CodeSPY Agent",
            name: "codespy",
            isDefault: true,
            modes: ["agent"],
            locations: ["panel", "editor"],
          },
        ],
        languageModelChatProviders: [
          { vendor: "copilot", displayName: "CodeSPY" },
        ],
        languageModelTools: [
          {
            name: "codespy_run_tests",
            toolReferenceName: "run_tests",
            displayName: "Run tests",
            userDescription:
              "Run the repository's tests in the session sandbox",
            modelDescription:
              "Run the repository's tests and return the summary",
            canBeReferencedInPrompt: true,
            inputSchema: {
              type: "object",
              properties: { selector: { type: "string" } },
              additionalProperties: false,
            },
          },
        ],
      },
      enabledApiProposals: [
        "defaultChatParticipant",
        "chatParticipantAdditions",
        "chatParticipantPrivate",
        "languageModelThinkingPart",
        "chatProvider",
        "chatSessionsProvider",
      ],
    },
    ExtensionHostKind.LocalProcess,
    { system: true },
  );

  void extension.getApi().then((api) => {
    class RunTests implements vscode.LanguageModelTool<{ selector?: string }> {
      async invoke() {
        return new vscode.LanguageModelToolResult([
          new vscode.LanguageModelTextPart("1 failed, 11 passed"),
        ]);
      }
      async prepareInvocation(): Promise<vscode.PreparedToolInvocation> {
        return {
          invocationMessage: new vscode.MarkdownString("Running the tests"),
          confirmationMessages: {
            title: "Run tests in the sandbox?",
            message: new vscode.MarkdownString(
              "The agent wants to run `pytest` (rule: `run_tests *`).",
            ),
          },
        };
      }
    }
    api.lm.registerTool("codespy_run_tests", new RunTests());

    const changed = new api.EventEmitter<void>();
    api.lm.registerLanguageModelChatProvider("copilot", {
      provideLanguageModelChatInformation() {
        return [
          {
            id: "codespy",
            name: "CodeSPY",
            family: "codespy",
            version: "1",
            maxInputTokens: 100000,
            maxOutputTokens: 8000,
            isDefault: true,
            isUserSelectable: true,
            capabilities: { toolCalling: true },
          },
        ];
      },
      async provideTokenCount() {
        return 0;
      },
      async provideLanguageModelChatResponse(
        _model,
        _messages,
        _options,
        progress,
      ) {
        progress.report(
          new vscode.LanguageModelTextPart(
            "(model not used: the participant answers itself)",
          ),
        );
      },
      onDidChangeLanguageModelChatInformation: changed.event,
    });
    changed.fire();

    api.chat.createChatParticipant(
      "codespy.agent",
      async (request, _context, response) => {
        response.markdown(`You asked: **${request.prompt}**\n\n`);
        const result = await api.lm.invokeTool("codespy_run_tests", {
          toolInvocationToken: request.toolInvocationToken,
          input: {},
        });
        const text = result.content
          .filter(
            (part): part is vscode.LanguageModelTextPart =>
              part instanceof vscode.LanguageModelTextPart,
          )
          .map((part) => part.value)
          .join("");
        response.markdown(`Tests: \`${text}\`\n\n`);
        const target = api.Uri.parse(
          "codespy-workspace:/backend/app/tokens.py",
        );
        const doc = await api.workspace.openTextDocument(target);
        const line = doc
          .getText()
          .split("\n")
          .findIndex((l) => l.includes("ttl = base - 1"));
        if (line >= 0)
          response.textEdit(
            target,
            api.TextEdit.replace(
              new api.Range(line, 0, line, doc.lineAt(line).text.length),
              "    ttl = base",
            ),
          );
        response.markdown("I changed `lifetime` to return `base`.");
      },
    );
  });
}
