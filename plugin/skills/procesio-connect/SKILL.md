---
name: procesio-connect
description: Connect Claude to PROCESIO and fix a connection that does not work. Use when the PROCESIO tools are missing, when a call asks for a sign-in or is refused, when someone sees the wrong workspace or account, or asks how to connect PROCESIO.
---

# Connect to PROCESIO

The connection is a server PROCESIO hosts, at `https://mcp.procesio.app/mcp`. Nothing is installed on the person's computer. They sign in with their PROCESIO account, in their own browser.

**Never ask for a password, an API key or a token in the conversation.** The sign-in page is the only place for a password.

## Sign in

The person does this part; tell them the steps for the app they use.

- **Claude Code:** type `/mcp`, choose `procesio`, then Authenticate. The browser opens the PROCESIO sign-in page.
- **Claude in the browser, the desktop app or Cowork:** open the plugin's page and connect `procesio` under Connectors. The app asks the same questions as for a custom connector: under OAuth client, choose your own client, enter the URL `https://mcp.procesio.app/mcp` and the client ID `mcp-claude`, and leave the secret empty. The app does not read the client ID from the plugin, so it has to be typed once.
- **Without the plugin's connector:** in Claude's settings, Connectors > Add custom connector, with the URL `https://mcp.procesio.app/mcp`. Under OAuth client, choose your own client, enter `mcp-claude` and leave the secret empty. Claude Code signed in with the same Claude account loads this connector too.

## Check it

Call `procesio_list_workspaces` and tell the person which workspaces you can see. If there are several, ask which one to use and pass its id as `workspace_id` from then on.

## When it does not work

| What happens | What to do |
|---|---|
| There are no tools named `procesio_...` | The server is not connected yet. Give the sign-in steps above. |
| It worked before, and now calls are refused | The sign-in expired. Disconnect PROCESIO in the app and connect it again. |
| Claude says it couldn't register with procesio's sign-in service | The client ID is missing. Connect again, choose your own OAuth client, and enter the URL `https://mcp.procesio.app/mcp` and the client ID `mcp-claude`. |
| The PROCESIO page says "Invalid parameter: redirect_uri" | PROCESIO does not accept this app's return address, and signing in again will not help. In Claude Code, add the connector in Claude's settings instead (steps above). Otherwise report it at https://github.com/Procesio-Externals/procesio-cli/issues with the name of the app. |
| The workspace the person wants is not in the list | They signed in with another account, or they are not a member. An administrator of that workspace can add them. |
| One operation is refused and the others work | Their role in the workspace does not allow it. An administrator can change the role. |

## PROCESIO on your own servers

This connection reaches PROCESIO in the cloud, at https://procesio.app. For a PROCESIO installed in a company's own environment, use the command line tool and the MCP server in https://github.com/Procesio-Externals/procesio-cli.
