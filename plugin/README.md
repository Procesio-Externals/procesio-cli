# PROCESIO plugin for Claude

Lets your own AI assistant build, run, validate and audit PROCESIO processes, forms and documents.

The plugin connects Claude to the MCP server PROCESIO hosts, and adds the instructions Claude needs to use it well. You sign in with your PROCESIO account. Claude then works in your workspaces with your permissions. Nothing runs on your computer.

## Install

In Claude Code:

```
/plugin marketplace add Procesio-Externals/procesio-cli
/plugin install procesio@procesio-cli
```

Then type `/mcp`, choose `procesio`, and sign in.

In Claude on the web, the desktop app or Cowork, open Customize > Plugins > Add marketplace and enter `Procesio-Externals/procesio-cli`. Install PROCESIO, then connect it under Connectors on the plugin's page. If you are asked for an OAuth client ID, enter `mcp-claude` and leave the secret empty.

On a Team or Enterprise plan, an owner may have to add it first.

## Try it

- "Why did the last run of my invoice import fail?"
- "Build a process that reads new orders from this API every morning and saves them in a Data Store."
- "Add a required phone number to the contact form."

## What Claude can do

Claude can read, create, change and run processes, forms, webhooks, schedules, Data Stores, data models and document templates. It cannot delete anything, and it never sees what your credentials hold. It is told to ask you before it activates a process version, turns on a schedule, or opens a form to the public.

## What is inside

- `procesio-build`: how to build, change, test and troubleshoot in a workspace.
- `procesio-connect`: signing in, and what to do when the connection fails.
- `procesio-platform-advisor`: whether PROCESIO fits, sizing and architecture.
- `sql-server-optimizer`: reviewing the SQL a process runs.

## PROCESIO on your own servers

The plugin reaches PROCESIO in the cloud (https://procesio.app). For your own installation, or to run the MCP server on your machine, see https://github.com/Procesio-Externals/procesio-cli.

Terms: https://procesio.com/terms. Privacy: https://procesio.com/privacy. Documentation: https://docs.procesio.com. Source and issues (Apache-2.0 licence): https://github.com/Procesio-Externals/procesio-cli.
