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
- **Claude in the browser, the desktop app or Cowork:** open the plugin's page, go to Connectors, and connect PROCESIO.
- **If the app asks for an OAuth client ID:** it is `mcp-claude`. Leave the client secret empty.

## Check it

Call `procesio_list_workspaces` and tell the person which workspaces you can see. If there are several, ask which one to use and pass its id as `workspace_id` from then on.

## When it does not work

| What happens | What to do |
|---|---|
| There are no tools named `procesio_...` | The server is not connected yet. Give the sign-in steps above. |
| It worked before, and now calls are refused | The sign-in expired. Disconnect PROCESIO in the app and connect it again. |
| The PROCESIO page says "Invalid parameter: redirect_uri" | PROCESIO does not accept this app's return address. Signing in again will not help: report it at https://github.com/Procesio-Externals/procesio-cli/issues with the name of the app. |
| The workspace the person wants is not in the list | They signed in with another account, or they are not a member. An administrator of that workspace can add them. |
| One operation is refused and the others work | Their role in the workspace does not allow it. An administrator can change the role. |

## PROCESIO on your own servers

This connection reaches PROCESIO in the cloud, at https://procesio.app. For a PROCESIO installed in a company's own environment, use the command line tool and the MCP server in https://github.com/Procesio-Externals/procesio-cli.
