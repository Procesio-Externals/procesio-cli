---
name: procesio-build
description: Work in a PROCESIO workspace through the PROCESIO connector. Use when someone wants to create, change, test, run, explain or troubleshoot a PROCESIO process, form, webhook, schedule, Data Store, data model or document template, asks what a process does, or asks why a run failed.
---

# Work in a PROCESIO workspace

The PROCESIO connector gives you tools named `procesio_...`. They act in the workspaces of the person who signed in, with that person's permissions. If you have none of these tools, or a call asks for a sign-in, use the `procesio-connect` skill.

Whether PROCESIO fits a problem, what it costs or how to size it is the `procesio-platform-advisor` skill.

## Start every task here

1. **Workspace.** Call `procesio_list_workspaces`. If there are several and the person did not name one, ask. Then pass its `workspace_id` in every call: without it a call acts in the default workspace.
2. **What exists.** Find the resource with its list tool and read it before you plan a change. `procesio_read_process` and `procesio_read_form` return readable text and cost the least.
3. **Guidance.** Load the topics for the task with `procesio_get_guidance`. A large topic answers with its outline first; ask for the sections you need.

| Task | Topics |
|---|---|
| Build or change a process | `playbook`, `process-config` |
| Build or change a form | `forms`, `form-config` |
| Create a webhook | `webhook-config` |
| Schedule a process | `scheduling` |
| Store data in PROCESIO | `datastore` |
| Create a document template | `document-config` |
| Create a data model | `datatype-config` |
| Design something larger | `patterns`, `best-practices` |

The shape of a `config` argument is only in those topics. Do not guess property names.

## Build a process

1. Find each action with `procesio_list_action_types`. Pass its name as `template` to get the exact labels of its properties.
2. If an action connects to another system, find the credential with `procesio_list_credentials`. If there is none, tell the person which type to create in PROCESIO. Never ask for a password or a key in the conversation.
3. Write one config with the whole process: variables, actions, connections, and the purpose of the process and of each action.
4. Call `procesio_create_process` with `dry_run`, fix what it reports, then call it without.
5. Call `procesio_verify_process` with `run` and a realistic payload. If the process sends or changes something outside PROCESIO, ask the person before you run it.
6. Call `procesio_audit_process` and fix what matters.

## Change a process that exists

- Use the tools that change one part: `procesio_edit_process_nodes`, `procesio_insert_process_node`, `procesio_add_process_variable`, `procesio_set_query_node`. `procesio_edit_process` replaces the whole definition, so anything you leave out is removed.
- Put all the changes to nodes in one `procesio_edit_process_nodes` call.
- **Versions.** An edit changes the draft. Once a process has an active version, forms, webhooks, schedules and plain runs keep using that version. So after an edit:
  1. test with `procesio_run_process_and_wait` and `version` set to `draft`;
  2. save the draft with `procesio_save_process_version`;
  3. ask the person, then call `procesio_activate_process_version`.

  `procesio_list_process_versions` tells you whether a version is active. Say clearly which of these steps you did. An edit nobody activated is not in use.

## Find out why a run failed

1. `procesio_list_instances` gives the latest runs, newest first.
2. `procesio_get_instance_status` with `actions` shows which action failed; with `variables` it shows the values at that point. It needs the process id as well as the run's id.
3. Read the process and compare the failing action with the values it received.
4. Explain the cause in plain words before you change anything.

A run that finished is not proof that it did its job. Check the output, or the rows, the file or the message it was meant to produce.

## Ask before you do these

- activate or deactivate a process, or activate a version;
- create a schedule or turn one on: it is active as soon as it exists;
- create a webhook: anyone who has the address can call it;
- open a form to people who are not signed in;
- stop a run: it cannot be resumed;
- run a process that writes to another system.

## What these tools do not do

- They delete nothing. The person deletes in PROCESIO.
- They never show, create or change what a credential holds.
- They do not build connectors, and they do not export or import resources. The command line tool does: https://github.com/Procesio-Externals/procesio-cli.

## When you finish

Say what you created or changed, by name and in which workspace, what you tested and with what result, and what is left for the person to do.
