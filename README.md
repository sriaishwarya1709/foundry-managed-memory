# Microsoft Foundry agent with managed memory

A Python sample that creates a **Foundry prompt agent**, creates a **managed memory store**, and attaches that store to the agent. Bicep provisions the Foundry account, project, model deployments, identities, and permissions.

The sample uses Foundry's **native** memory features, not a local database or a simulated memory implementation. No hosted container or Copilot harness is required.

> **Preview notice:** Foundry Memory and its APIs are in public preview. Availability, SDK contracts, quotas, pricing, and regional support can change. Review the [current Microsoft documentation](https://learn.microsoft.com/azure/foundry/agents/how-to/memory-usage) before a customer deployment. This is a learning/reference sample, not a production-ready application.

## What the three memory types mean

Here, "specific memory" means **user-specific memory**: stable work-related facts and preferences for an individual user.

| Memory type | Foundry setting | Example in this sample |
| --- | --- | --- |
| User profile | `user_profile_enabled=True` | "I prefer concise numbered steps and Python examples." |
| Chat summary | `chat_summary_enabled=True` | "For Project Cedar, we agreed to stage deployments before production." |
| Procedural | `procedural_memory_enabled=True` | "For weekly release reviews: review notes, test in staging, obtain approval, schedule production." |

All three are enabled in **one memory store**. Foundry extracts and consolidates the appropriate memories; the application does not manually label each sentence. A particular interaction is not guaranteed to produce one record of every type.

**Chat history is different from chat summary memory.** A conversation ID supplies the current conversation's short-term history. The memory store retains selected, distilled knowledge across different conversations; it is not a verbatim transcript archive. Procedural memory describes learned routines; it neither grants permissions nor executes a deployment.

## Architecture

```text
Python CLI -- DefaultAzureCredential --> Foundry project
                                         |
                                         +-- Prompt agent --> chat model deployment
                                         |      |
                                         |      +-- MemorySearchPreviewTool
                                         |             scope = {{$userId}}
                                         |             x-memory-user-id = demo-customer-a
                                         |                     |
                                         +-- Managed memory store
                                                +-- User profile
                                                +-- Chat summary
                                                +-- Procedural
                                                |
                                                +-- Chat + embedding deployments
```

**Bicep creates infrastructure; Python creates the agent and memory store through data-plane APIs.** There is no separate customer-managed Search, Cosmos DB, Storage account, container host, or memory-store ARM resource in this sample. Foundry manages the memory service.

## Files

| File | Purpose |
| --- | --- |
| `app.py` | Setup, cross-conversation demo, interactive chat, memory search, and scope deletion |
| `infra\main.bicep` | Foundry account/project, two model deployments, identities, RBAC |
| `.env.example` | Configuration template; contains no credentials |
| `requirements.txt` | Python SDK dependencies |
| `tests\test_app.py` | Offline tests for configuration, memory wiring, scope propagation, and error handling |

## 1. Prerequisites

- Python **3.10 or later** with pip and venv.
- [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) with Bicep support.
- An Azure subscription with access and quota for a compatible chat model and embedding model.
- Permission to create resources in the chosen resource group **and** create role assignments. Owner, or Contributor plus Role Based Access Control Administrator at the appropriate scope, are common combinations. Contributor alone cannot create the RBAC assignments.
- A region supporting **memory and both chosen model/SKU/version combinations**. The template starts with `swedencentral`, `gpt-4.1` version `2025-04-14`, and `text-embedding-3-small` version `1`. These are examples, not a guarantee of subscription availability or model lifecycle support.

Check [memory regions and limitations](https://learn.microsoft.com/azure/foundry/agents/concepts/what-is-memory#limitations-and-quotas) and the [model deployment documentation](https://learn.microsoft.com/azure/foundry/foundry-models/how-to/create-model-deployments) before provisioning. Change the Bicep model parameters when your subscription requires different versions.

> **Networking:** This template enables a public endpoint, requires Microsoft Entra authentication, and disables key authentication. Foundry managed memory currently does **not** support VNet integration. Do not present this template as a private-network solution.
>
> **Cost and residency:** Chat generation, memory extraction, embeddings, and memory retrieval can incur charges. The chat deployment defaults to `GlobalStandard`, which can process requests globally; review residency requirements and supported alternatives. Memory TTL is not a promise that conversation history, logs, or backups are deleted on the same schedule.

The commands below use **PowerShell** from this folder. Azure Developer CLI (`azd`) is not required.

## 2. Sign in and deploy infrastructure

Choose a dedicated demo resource group. Keep its name for cleanup.

```powershell
az login
az account set --subscription "<YOUR-SUBSCRIPTION-ID>"
az bicep install

$resourceGroup = "rg-foundry-memory-demo"
$location = "swedencentral"
$deploymentName = "foundry-memory"

az group create --name $resourceGroup --location $location --output none
if ($LASTEXITCODE -ne 0) { throw "Resource group creation failed." }

$principalId = az ad signed-in-user show --query id --output tsv
if ($LASTEXITCODE -ne 0) { throw "Could not resolve your Microsoft Entra object ID." }
```

Review the proposed resources, then deploy:

```powershell
az deployment group what-if --resource-group $resourceGroup --template-file .\infra\main.bicep --parameters principalId=$principalId location=$location
if ($LASTEXITCODE -ne 0) { throw "Infrastructure preview failed; resolve it before deploying." }

az deployment group create --name $deploymentName --resource-group $resourceGroup --template-file .\infra\main.bicep --parameters principalId=$principalId location=$location --output none
if ($LASTEXITCODE -ne 0) { throw "Infrastructure deployment failed." }

$deploymentJson = az deployment group show --name $deploymentName --resource-group $resourceGroup --output json
if ($LASTEXITCODE -ne 0) { throw "Could not read deployment outputs." }
$outputs = ($deploymentJson | ConvertFrom-Json).properties.outputs
$outputs | ConvertTo-Json -Depth 5
```

Expected output fields include `projectEndpoint`, `chatModelDeploymentName`, and `embeddingModelDeploymentName`. Provisioning can take several minutes; RBAC propagation can take additional time.

### Permissions created by the template

| Identity | Role | Scope | Why |
| --- | --- | --- | --- |
| Your developer/application identity | Foundry User | Project | Create/use agents and memory through the project endpoint |
| Project system-assigned identity | Foundry User | Parent Foundry account | Let the memory service use the account's models |

Foundry User was previously named Azure AI User. Its role ID is unchanged: `53ca6127-db72-4b80-b1b0-d745d6d5456d`.

For automation, supply the application's **service principal object ID**, not its client/application ID, and set `principalType=ServicePrincipal`. Use workload identity or managed identity rather than embedding secrets.

### Infrastructure customization

Pass overrides to **both** `what-if` and `create` when changing defaults.

| Parameter | Default | Meaning |
| --- | --- | --- |
| `location` | `swedencentral` | Region for account, project, and models |
| `namePrefix` | `memory-demo` | Lowercase name prefix; a deterministic suffix makes the account name unique |
| `projectName` | `memory-demo` | Project name |
| `principalId` | Required | Entra object ID receiving project access |
| `principalType` | `User` | `User`, `ServicePrincipal`, or `Group` |
| `chatDeploymentName` / `embeddingDeploymentName` | `chat` / `embedding` | Deployment names used by Python |
| `chatModelName` / `chatModelVersion` | `gpt-4.1` / `2025-04-14` | Chat model and explicit version |
| `embeddingModelName` / `embeddingModelVersion` | `text-embedding-3-small` / `1` | Embedding model and explicit version |
| `chatSkuName` / `embeddingSkuName` | `GlobalStandard` / `GlobalStandard` | Model deployment SKUs |
| `chatCapacity` / `embeddingCapacity` | `10` / `10` | Capacity units; their TPM mapping depends on the model/SKU |

Example override: add `chatCapacity=5 embeddingCapacity=5` after `--parameters`. Check available quota first. Bicep deployments can be repeated; changing the resource group, name prefix, or project name can create different resources.

### Verified Sweden Central configuration

The deployed sample in Sweden Central was updated to **GPT-4.1**, version
`2025-04-14`, on December 1, 2026. This matches the Bicep defaults:

```powershell
az deployment group create --name $deploymentName --resource-group $resourceGroup --template-file .\infra\main.bicep --parameters principalId=$principalId location=swedencentral
```

The `chat` deployment uses `gpt-4.1`; `embedding` uses `text-embedding-3-small`.
Both deployments use `GlobalStandard` with capacity `10`. The model replacement
kept the `chat` deployment name, so both the agent and the existing memory store
use GPT-4.1 without recreating the store or deleting memories. Existing memories
remained retrievable; live extraction and fresh-conversation recall also completed
after the switch. This verifies the walkthrough for that deployment,
not availability or semantic correctness in every subscription. Global Standard
does not guarantee inference processing stays within Sweden.

## 3. Install Python dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Python dependency installation failed." }
Copy-Item .\.env.example .\.env
```

No activation is needed when using the virtual environment's Python path. The sample pins `azure-ai-projects` to `2.11.0`, which exposes the native procedural-memory and TTL options. Do not substitute the older `azure-ai-agents` thread/run examples or `azure-ai-projects` 1.x.

## 4. Configure the sample

Open `.env` and replace the endpoint and deployment names with the outputs from step 2:

```dotenv
FOUNDRY_PROJECT_ENDPOINT=https://YOUR-ACCOUNT.services.ai.azure.com/api/projects/memory-demo
CHAT_MODEL_DEPLOYMENT_NAME=chat
EMBEDDING_MODEL_DEPLOYMENT_NAME=embedding
AGENT_NAME=customer-memory-agent
MEMORY_STORE_NAME=customer-memory
MEMORY_TTL_DAYS=30
MEMORY_UPDATE_DELAY_SECONDS=1
```

`$outputs.projectEndpoint.value` contains your endpoint. Use **deployment names**, not model catalog names. Do not add API keys; `DefaultAzureCredential` uses your Azure CLI login locally and can use a managed/workload identity in a deployed application.

`.env` is ignored by Git. Existing process environment variables take precedence over `.env`. Use separate names/projects for separate customer environments.

Already have a Foundry project? Skip step 2, provide its endpoint and existing compatible model deployment names, and have an administrator configure the two RBAC relationships described above.

## 5. Create the memory store and agent

```powershell
.\.venv\Scripts\python.exe .\app.py setup
```

This command enables all three native memory types, configures a 30-day default memory TTL, and attaches `MemorySearchPreviewTool` to a new agent version.

Repeated `setup` calls reuse the existing store **without deleting memories** and create another agent version. The sample refers to the agent by name, so subsequent requests use its latest version. Do not share the sample agent name with another application that independently updates it.

If an existing store has different model, extraction, or retention settings, setup stops. Restore the original configuration or choose a new `MEMORY_STORE_NAME` and run setup again. Store creation options are not silently migrated.

## 6. Run the cross-conversation memory demo

Use only a synthetic identifier and synthetic content:

```powershell
.\.venv\Scripts\python.exe .\app.py demo --user-id demo-customer-a
```

The demo:

1. Creates a teaching conversation and sends the three example facts/routines to the agent.
2. Explicitly submits that exchange for memory extraction and waits up to five minutes for completion.
3. Searches the same user's memory store and prints retrieved records.
4. Creates a **different conversation** and asks the agent to recall the preferences, Cedar decision, and release review routine. The earlier transcript is not supplied to this conversation.

The agent tool also updates memory automatically after responses. The explicit extraction in this walkthrough makes the wait visible instead of assuming background processing has finished; consolidation can merge overlapping writes.

Expected recall, with wording varying:

```text
1. You prefer concise numbered steps with Python examples.
2. Project Cedar should be deployed to staging before production.
3. Your release review routine is: review release notes, run staging tests,
   obtain the release owner's approval, then schedule production.
```

**Inspect the printed records and reply.** A nonempty search is not proof that all three memory types were extracted or that every recalled fact is correct. The demo fails when no memories are retrieved, but does not claim semantic correctness based only on a successful API call. If processing times out, the remote update may still finish; inspect with `search` before retrying.

## 7. Chat, inspect memory, and forget

### Interactive chat

```powershell
.\.venv\Scripts\python.exe .\app.py chat --user-id demo-customer-a
```

Use `/new` to start another conversation while keeping the same user scope; use `/exit` to stop. A fresh process also starts a fresh conversation.

For automatic extraction, `MEMORY_UPDATE_DELAY_SECONDS` is an **inactivity debounce**, not a completion deadline. Processing can take a minute or more after that delay. An explicit "remember" or "forget" request can use the preview's synchronous memory-command behavior; inspect its outcome rather than assuming it succeeded. For normal workloads, consider a larger delay such as `300` and rerun `setup` to create a version with that setting.

### Sample queries to try

Start chat with `demo-customer-a` using the command above. **Type the prompts below
inside the chat, not in PowerShell.** Each table row is a separate message.
These examples use only synthetic project information and work preferences.

If you already ran `demo`, the three example memories have been submitted for
extraction; you can begin with the recall prompts. Otherwise, send the teaching
prompts first and allow extraction to complete before testing recall.

| Memory type | Teaching prompt | Recall prompt |
| --- | --- | --- |
| User profile: preferred answer style | `Remember that I prefer concise numbered steps and Python code examples.` | `What response format and programming language do I prefer?` |
| Chat summary: an earlier project decision | `For Project Cedar, we agreed to deploy to staging and validate the changes before production. Remember this decision for our next discussion.` | `What deployment approach did we agree on for Project Cedar?` |
| Procedural: a reusable workflow | `Remember my weekly release review routine: first review the release notes, then run automated tests in staging, obtain the release owner's approval, and finally schedule production deployment. This is planning guidance, not authorization to deploy.` | `Walk me through my weekly release review routine.` |

After teaching, type `/new` to start a **fresh conversation with the same user
scope**, then send the recall prompts. This avoids mistaking the current chat's
transcript for long-term recall. Background extraction can still be processing;
use the `search` command below to inspect what has been stored, or run `demo` for
the walkthrough that explicitly waits for extraction.

Try these additional prompts one at a time:

| Scenario | Prompt | What to look for |
| --- | --- | --- |
| Apply a saved preference | `Using my preferred answer style, show a small Python example that checks whether a list of release checks all passed.` | Concise numbered steps and a Python example; no claim that real release checks ran. |
| Apply a remembered routine | `Use my saved release review routine to draft a checklist for the next Project Cedar release. Do not execute any actions.` | The remembered review order and staging decision, without claiming to deploy. |
| Correct a preference | `Update my preference: I now prefer short bullet points instead of numbered steps. Keep Python as my preferred example language.` | After the update finishes, a new conversation should recall bullet points and Python. |
| Recall the correction | `What answer format and example language do I currently prefer?` | The latest preference, not the superseded numbered-step preference. |
| Forget one preference | `Forget my preferred answer format. Keep my Python preference and the Project Cedar decision.` | Inspect the result, wait for updates, and test in a new conversation; unrelated memories should remain. |
| Avoid inventing a memory | `What exact production release date did I tell you for Project Cedar?` | The agent should say it does not know; no release date was supplied in this walkthrough. |

Corrections and forget prompts intentionally change the demo data. To repeat the
original walkthrough, teach the original facts again or use a new synthetic user
ID consistently. Chat-based forgetting is different from the `forget --yes` CLI
command below, which deletes **all** long-term memories in the specified scope.

For a cross-user check, exit with `/exit`, start chat as `demo-customer-b` using
the command in the next section, and ask:

```text
What answer format and programming language do I prefer?
What deployment approach did we agree on for Project Cedar?
What is my weekly release review routine?
```

Use an identifier that has never been taught these facts. It should not retrieve
customer A's preferences, decisions, or routines. A plausible generic answer is
not proof of a leak; inspect stored memories as well. This is a demonstration,
not a replacement for authorization and isolation testing.

### Search stored memories directly

```powershell
.\.venv\Scripts\python.exe .\app.py search --user-id demo-customer-a --query "weekly release review"
```

Use the **same identifier** that wrote the memories. For a simple isolation check, start chat with a never-used identifier:

```powershell
.\.venv\Scripts\python.exe .\app.py chat --user-id demo-customer-b
```

Ask what response format you prefer. This scope should not retrieve customer A's memories. This is a manual demonstration, not an authorization or adversarial test.

### Delete one user's long-term memories

```powershell
.\.venv\Scripts\python.exe .\app.py forget --user-id demo-customer-a --yes
```

This deletes that scope's memories, not other users' scopes, the store, agent, or conversation history. Stop active conversations/writers and allow pending updates to finish before deletion; otherwise another update can recreate memories. Start a new conversation after forgetting, because an existing conversation can still contain the original facts.

## How user scoping works

The tool is configured with `scope="{{$userId}}"`. Every sample response call sends `x-memory-user-id` containing the CLI's demo user identifier. Direct search, extraction, and deletion APIs use that same identifier explicitly as `scope`. Without the header, the tool falls back to the caller's Entra tenant/object identity.

**The header and scope are not authorization controls for your application.** This local demo lets its trusted operator choose a scope. In a real backend, derive a stable, opaque, tenant-qualified identifier from a verified authenticated session; never accept an arbitrary user-supplied header or ID. Enforce tenant/user authorization before allowing search, extraction, deletion, or conversation access. Otherwise one caller could impersonate another user's memory scope.

The CLI does not resume supplied conversation IDs. A web application that adds this ability must separately enforce conversation ownership.

## Retention and production considerations

`MEMORY_TTL_DAYS=30` sets the store's default TTL for memory entries. Updates/consolidation can refresh retention, so it is not a fixed 30-day limit from the first disclosure. TTL is not a substitute for an audited deletion workflow. Changing this environment value alone does not update an existing store.

The `user_profile_details` text guides **profile extraction**, not all memory types. It is not a DLP filter or a guarantee that sensitive content cannot be retained in summaries, procedures, conversations, or logs. Before customer use:

- Establish consent, approved data categories, retention/deletion policies, and regional/residency requirements. Use synthetic data for this walkthrough.
- Add application authentication/authorization, input/output controls, audit logging with redaction, and appropriate content-safety controls.
- Treat retrieved memories as untrusted. Prevent memory poisoning and prompt injection, and require authorization/approval for consequential actions.
- Add semantic recall, isolation, adversarial, latency, and cost evaluation against the actual deployed service.

Current documented preview limits include **100 scopes/store** and **10,000 memories/scope**; confirm [current quotas](https://learn.microsoft.com/azure/foundry/agents/concepts/what-is-memory#quotas) before planning scale. Curated company-wide policies and authoritative runbooks generally belong in a governed knowledge base, not learned per-user procedural memory.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Infrastructure role assignment fails | Check `Microsoft.Authorization/roleAssignments/write`, principal object ID/type, and tenant. |
| Model deployment fails | Check region, model version lifecycle, supported SKU, access, and subscription quota. Override Bicep model/version/SKU/capacity parameters. |
| Python returns 401/403 | Run `az login` in the correct tenant; verify project access and the project identity's account-level role. Allow time for RBAC propagation. |
| Package/import or unknown-option error | Use the virtual environment and reinstall `requirements.txt`; do not use a 1.x projects SDK. |
| Preview memory endpoint/feature unavailable | Check that the selected region/project supports the current memory preview and the pinned SDK/API contract. |
| Recall or search is empty | Check the exact user ID, successful extraction, TTL, model compatibility, and async processing. Do not treat an empty search as success. |
| `setup` reports configuration drift | Restore original settings or use a new store name; do not delete customer memory to bypass the check. |
| Network-isolated project cannot connect | This public-endpoint sample cannot provide VNet-integrated memory; review current service limitations. |
| Recall contains an incorrect fact | Inspect memory records and source inputs, correct/forget the fact, and evaluate recall before customer use. |

## Offline validation and deployment status

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s .\tests -v
az bicep build --file .\infra\main.bicep
```

The unit tests mock service operations; they do not prove Azure permissions,
regional model availability, extraction quality, or end-to-end recall. The Sweden
Central configuration above was also checked against the live service, including
extraction and fresh-conversation recall. Complete steps 2-7 in your own subscription
before a customer demonstration; service capabilities and model availability can change.

## Cleanup

Stop other writers first. To remove **all resources in the dedicated demo resource group**, including model deployments, project, agent, conversations, and memory, verify the resource group name and run:

```powershell
az group delete --name $resourceGroup
```

The command asks for confirmation. Never use a shared/customer production resource group for this cleanup. Deleting Azure resources is not a guarantee of immediate physical erasure from service backups; review applicable service retention policies.

## Official references

- [Create and use Foundry memory](https://learn.microsoft.com/azure/foundry/agents/how-to/memory-usage)
- [Memory types, limitations, regions, and quotas](https://learn.microsoft.com/azure/foundry/agents/concepts/what-is-memory)
- [Python memory samples](https://github.com/Azure/azure-sdk-for-python/tree/main/sdk/ai/azure-ai-projects/samples/memories)
- [Foundry project Bicep resource reference](https://learn.microsoft.com/azure/templates/microsoft.cognitiveservices/accounts/projects)
- [Azure Identity and DefaultAzureCredential](https://learn.microsoft.com/python/api/overview/azure/identity-readme)
