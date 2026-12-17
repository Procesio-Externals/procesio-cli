"""Romanian catalogue for this distribution.

Generated from the publication plan. `framework-map check` lists anything
a new component adds that is not translated here yet.
"""
from __future__ import annotations

# category labels
CATS = {
    "Data & databases": "Date & baze de date",
    "Framework core": "Nucleul framework-ului",
    "Other": "Altele",
    "PROCESIO & automation": "PROCESIO & automatizare",
    "Web automation": "Automatizare web",
}

TOOL_DESC = {
    "model-router": "Alege modelul AI pe care să ruleze un sub-agent: cel mai ieftin care face bine treaba și niciodată peste modelul firului principal. Merge pentru modele Claude, OpenAI, Google, Mistral și open-weight, pentru un server local de modele, și spune clar când clientul (o aplicație conectată prin MCP, ca ChatGPT sau Live Intelligence) își rulează propriile modele. E determinist și offline: nu apelează niciun model. În Claude Code aceleași reguli se aplică singure, prin hook-ul din `.claude/settings.json`.",
    "connector-builder": "AI Connector Builder (connector-builder.procesio.app): transformă documentația unui API într-un connector .nupkg de Custom Action PROCESIO compilat, printr-un pipeline LLM în 8 etape (gather -> clarify -> plan -> generate -> validate -> compile -> fix -> deliver). Conduce tot ciclul de build, citește/scrie fișierele generate, descarcă artefactul .nupkg (de urcat în PROCESIO pentru testare live), inspectează logurile/telemetria și editează baza de cunoștințe a builder-ului (prompturi, module de spec, exemple, reguli de validare). Două moduri de auth, ambele -> token Bearer: o cheie API acb_, sau username/parolă via /auth/login.",
    "framework-map": "Regenerează harta framework-ului, interactivă și bilingvă (EN implicit / RO) - un singur fișier HTML autonom care vizualizează fiecare tool, agent, skill și acțiune din registrul viu (până la nivel de argument), plus bucla de orchestrare, diagrama cine-declanșează-ce, programările, memoria de context/stare/cunoștințe și exemple de utilizare. Făcut pentru a prezenta framework-ul Agents-and-Tools unei echipe.",
    "mysql": "Interogări MySQL/MariaDB read-only peste pymysql, cu profile de conexiune numite. Implicit doar SELECT (--write pentru a suprascrie); întoarce rânduri ca JSON; introspecție de schemă/tabele. MySQL nu are un intent de read-only, deci write-guard-ul e mecanismul de forțare.",
    "procesio": "Platforma de automatizare low-code PROCESIO (procesio.app/.com). Acoperire 1:1 completă a Web API-ului: fiecare endpoint e o acțiune (nume <metodă>-<cale>) plus scurtături ergonomice, un `request` generic și un `export` (transport .procesio). Auth duală (cheie API per-workspace, sau sesiune cookie username/parolă) cu un depozit de profile multi-credential; --profile alege contul/cheia, --workspace-id setează workspace-ul activ.",
    "sqlserver": "Interogări SQL Server read-only peste pyodbc, cu profile de conexiune numite. Implicit doar SELECT (--write pentru a suprascrie); întoarce rânduri ca JSON; introspecție de schemă/tabele.",
    "web": "Conduce aplicații web care NU au API prin Playwright, refolosind sesiuni de login SALVATE ca să ne autentificăm o dată și să reutilizăm. Sesiunile sunt Playwright storageState (cookie-uri + localStorage) per site numit, stocate gitignored sub tools/web/sessions/<name>.json - țin auth live și sunt SENSIBILE (niciodată comise, niciodată afișate). Alte tool-uri și agentul de outreach îl apelează ori de câte ori trebuie să se conecteze la un site sau să facă research web mai adânc. Pe bază de acțiuni. Fără API HTTP; o abstracție BrowserDriver împachetează Playwright (importat lazy) ca tool-ul să se încarce chiar și înainte ca browserele să fie instalate. SESIUNI DEȚINUTE DE BROKER: run/get-text/screenshot pe o sesiune deținută de un broker de serializare (whatsapp/ryver/fgo/mirro) rulează ÎN acel broker, serializate cu comenzile tool-ului proprietar. --direct trece peste (backup).",
    "xlsx": "Citește workbook-uri Excel locale (.xlsx/.xlsm) - listează foi, citește o foaie ca JSON, sau aruncă tot fișierul în text. Fără credentiale.",
}

AGENT_DESC = {
    "connector-builder": "Agent de orchestrare pentru construirea de connectoare PROCESIO. Conduce tool-ul `connector-builder` (clientul REST al AI Connector Builder de la connector-builder.procesio.app) și tool-ul `procesio` ca să ruleze bucla completă: generează un connector de Custom Action din documentația API → descarcă .nupkg-ul compilat → îl urcă în PROCESIO → îl testează live → întoarce eșecurile ca să îmbunătățească connectorul (și, pentru probleme sistemice, baza de cunoștințe a builder-ului). E partea executabilă a playbook-ului build→test→improve din acest folder și puntea către playbook-ul de build-and-test al agentului procesio. Mecanica tool-ului stă în tools/connector-builder/; metodologia stă aici.",
    "procesio": "Agent de build-and-test PROCESIO. Știe cum să creeze use case-uri, să editeze resurse și să îmbunătățească implementări pe platforma PROCESIO și impune disciplina de build-and-test: servește playbook-ul operațional + best practices, emite checklist-ul riguros de self-test, rulează o poartă de verify automatizabilă pe un proces live (validare, paritate designer-vs-runtime, rulare + citire status instanță) și auditează static un proces pentru mirosuri de ineficiență / UX / robustețe. Metodologia stă în acest folder; mecanica tool-ului stă în tools/procesio/.",
}

SKILL_DESC = {
    "solution-spec": "Transformă o cerere de build sau de design într-o specificație de implementare completă și structurată înainte să se construiască ceva, ca rezultatul să iasă coerent și nicio decizie să nu fie luată pe întuneric. Folosește ori de câte ori cineva cere să CONSTRUIEZI sau să PROIECTEZI ceva netrivial în Agents-and-Tools sau procesio-cli (un proces PROCESIO sau un PoC de client, un tool sau o acțiune nouă, un agent, o soluție) iar cererea nu e deja o schimbare atomică complet specificată. Rulează intake-ul, pune doar întrebările pivotale, completează restul prin inferență logică și marchează fiecare decizie cu felul în care se inversează, semnalează ce poate răspunde doar un om și scrie o specificație codată, gata de build. NU folosi pentru: o editare atomică deja specificată; o întrebare factuală; operarea sau rularea unei resurse existente (procesio-cli); sfaturi de fezabilitate sau arhitectură fără spec (procesio-platform-advisor); sau ingineria mecanicii unui pachet de skill (agent-skill-engineer).",
    "procesio-cli": "Operează și depanează resurse PROCESIO prin CLI-ul sau MCP-ul acestui repository. Folosește când inspectezi, creezi, editezi, rulezi, validezi, auditezi, exporți, imporți, programezi, declanșezi, testezi sau verifici un proces PROCESIO, un formular, un document, un webhook, o credențială, un model de date, o Custom Action, un workspace sau o instanță de execuție.",
    "procesio-setup": "Conectează această instalare la un workspace PROCESIO, ca serverul MCP și CLI-ul să îl poată accesa. Folosește la prima rulare, după instalarea plugin-ului, când un apel eșuează cu auth_required, missing_secrets sau fără credențial stocat, când cineva întreabă cum să adauge o cheie API ori un al doilea mediu, când comuți între medii PROCESIO, sau când un tool raportează o cerință de mașină lipsă.",
    "procesio-cli-maintainer": "Modifică sau revizuiește codul sursă al repository-ului procesio-cli. Folosește pentru a adăuga o acțiune CLI nouă, a edita un manifest sau o implementare CLI, a schimba registrul sau serverul MCP, a modifica runtime-ul unui agent, routerul de capabilități generat, sincronizarea CLAUDE.md, o poartă de CI, teste, gestionarea credențialelor, contractul JSON sau politica de reversibilitate; folosește pentru implementarea repository-ului, diff-uri, referințe de integrare stricate și sincronizarea manifest-la-skill. NU folosi pentru operații pe workspace-ul PROCESIO sau când livrabilul principal e un pachet de Agent Skill, redactarea unui SKILL.md, granițele de rutare ale unui skill sau evaluarea comportamentală a unui skill.",
    "agent-skill-engineer": "Construiește pachete reutilizabile de Agent Skill și sisteme de rutare și evaluare pentru SKILL.md. Folosește când livrabilul principal e un Agent Skill: transformi un workflow repetat de agent într-un skill, redactezi sau revizuiești un SKILL.md ori un skill de domeniu (de ex. skill-ul de optimizare SQL), schimbi descrierea sau granița de declanșare a unui skill, împarți conținutul unui skill în referințe, scripturi sau asset-uri progresive, construiești baseline-uri cu rubrică fixă și evaluări A/A sau A/B de skill, ori auditezi un pachet de skill. NU folosi pentru implementare obișnuită de repository, operații pe workspace, design CLI nelegat, creare de imagini sau conținut de unică folosință.",
    "procesio-platform-advisor": "Evaluează dacă PROCESIO poate susține un flux de lucru și ce arhitectură se potrivește. Folosește pentru capabilitatea produsului, fezabilitate, evaluarea unui caz de utilizare, limite de integrare, prețarea PROCESIO, calcul de cost, câte EE-uri sunt necesare pentru un volum zilnic, dimensionarea capacității mediilor de execuție, comparații cu Zapier, Make, MuleSoft sau Workato, on-prem versus cloud, dovezi de conformitate, strategie RPA și decizia asupra căror procese de business să fie automatizate înainte de implementare.",
    "sql-server-optimizer": "Optimizator T-SQL de SQL Server pentru SQL simplu și workflow-uri PROCESIO. Rescrie interogări, proceduri stocate, funcții și scripturi în cod mai rapid, mai curat, gata de producție. Detectează variabilele inline PROCESIO și SQL-ul cu parametri nativi, convertindu-le corect. Îmbunătățește ordinea de JOIN, asigură sargabilitate și siguranță de tip, forțează izolarea READ UNCOMMITTED și header-e de semnătură pe toate obiectele și scoate un bloc de mapare a parametrilor plus note concise. Folosește MEREU acest skill când userul: lipește orice T-SQL; cere să optimizezi, revizuiești, repari, cureți, rescrii sau îmbunătățești SQL; întreabă de ce e lentă o interogare; întreabă de indexuri, parameter sniffing sau planuri de execuție; folosește fraze de tip \"optimizează această interogare\", \"revizuiește-mi procedura\", \"parametrizează asta\", sau \"PROCESIO SQL\".",
}

TRIG = {
    "which model should this sub-agent run on / pick a model for a subagent": "pe ce model să ruleze sub-agentul ăsta / alege un model pentru un sub-agent",
    "use a cheaper model for simple subtasks / save tokens with sub-agents": "folosește un model mai ieftin pentru subtask-uri simple / economisește tokeni cu sub-agenți",
    "choose between opus, sonnet and haiku (or gpt sol, terra, luna) for a task": "alege între opus, sonnet și haiku (sau gpt sol, terra, luna) pentru o sarcină",
    "ce model folosesc pentru sub-agenți / alege modelul pentru un subtask": "ce model folosesc pentru sub-agenți / alege modelul pentru un subtask",
    "which models does the sub-agent policy know / change the level of a model or a kind of work": "ce modele cunoaște politica de sub-agenți / schimbă nivelul unui model sau al unui tip de muncă",
    "send a PDF for signature to an outside signer (no PROCESIO account) / public signing envelope; void or read a public envelope": "trimite un PDF la semnat către un semnatar extern (fără cont PROCESIO) / plic public de semnare; anulează sau citește un plic public",
    "what is this process for / read a process's documented purpose, action purposes and canvas areas": "la ce folosește acest proces / citește scopul documentat al unui proces, scopul acțiunilor și zonele de pe canvas",
    "which processes in this workspace are undocumented / map a workspace I do not know": "ce procese din acest workspace nu sunt documentate / harta unui workspace pe care nu-l cunosc",
    "see a process in the designer / screenshot a process canvas / check how the areas and actions look": "vezi un proces în designer / captură de ecran a canvas-ului unui proces / verifică cum arată zonele și acțiunile",
    "embed a procesio form in a website / another web app / a portal": "integrează un formular procesio într-un site / altă aplicație web / un portal",
    "procesio form sdk / embed code for a form / iframe a procesio form": "sdk-ul de formulare procesio / codul de integrare al unui formular / un formular procesio într-un iframe",
    "approve / revise the plan / regenerate files / download the connector artifact": "aprobă / revizuiește planul / regenerează fișiere / descarcă artefactul connectorului",
    "audit a procesio process for best practices": "auditează un proces procesio pentru best practices",
    "build a PROCESIO custom action / connector from API docs": "construiește un custom action / connector PROCESIO din documentația API",
    "build a PROCESIO custom action / connector from API docs and test it": "construiește o custom action / un connector PROCESIO din documentația API și testează-l",
    "build a procesio use case": "construiește un use case procesio",
    "build the bilingual framework map (EN/RO)": "construiește harta bilingvă a framework-ului (EN/RO)",
    "create / run / drive an AI Connector Builder build": "creează / rulează / conduce un build AI Connector Builder",
    "delete a process / form / document / webhook / credential": "șterge un proces / formular / document / webhook / credential",
    "download a flow-instance file (Generate-Document output)": "descarcă un fișier de instanță de flux (output Generate-Document)",
    "drive the AI Connector Builder end to end (gather → plan → generate → compile)": "conduce AI Connector Builder de la cap la coadă (colectare → plan → generare → compilare)",
    "drive/scrape a website that has no API, using a saved login session; deeper web research": "conduce/scrapează un site fără API, cu o sesiune de login salvată; research web mai adânc",
    "duplicate a process / copy a process / clone a process": "duplică un proces / copiază un proces / clonează un proces",
    "edit the connector builder's prompts / spec modules / examples (improve generation)": "editează prompturile / modulele de spec / exemplele connector builder-ului (îmbunătățește generarea)",
    "export procesio": "export procesio",
    "generate a .nupkg connector for PROCESIO from documentation": "generează un connector .nupkg pentru PROCESIO din documentație",
    "how do I run the connector build → test → improve loop": "cum rulez bucla build → test → îmbunătățire a connectorului",
    "how should I build / test in procesio": "cum ar trebui să construiesc / testez în procesio",
    "import procesio / import a .procesio bundle": "import procesio / importă un bundle .procesio",
    "improve a procesio implementation": "îmbunătățește o implementare procesio",
    "launch procesio process": "lansează un proces procesio",
    "layout / re-lay-out a process canvas; read or inspect a flow graph": "aranjează / re-aranjează canvasul unui proces; citește sau inspectează un graf de flux",
    "list / add / set the default procesio environment (<Client>-<ENV>); bind a credential to an environment": "listează / adaugă / setează mediul procesio implicit (<Client>-<ENV>); leagă o credențială de un mediu",
    "list MySQL tables or columns": "listează tabele sau coloane MySQL",
    "list SQL Server tables or columns": "listează tabele sau coloane SQL Server",
    "list forms / list documents; get or toggle a process; AI Decisional": "listează formulare / documente; ia sau comută un proces; AI Decisional",
    "list procesio processes": "listează procesele procesio",
    "procesio": "procesio",
    "procesio api": "procesio api",
    "procesio endpoint": "procesio endpoint",
    "procesio export": "procesio export",
    "procesio instance": "procesio instance",
    "procesio workspace": "procesio workspace",
    "query a MySQL / MariaDB database": "interoghează o bază de date MySQL / MariaDB",
    "query a SQL Server / MSSQL database": "interoghează o bază de date SQL Server / MSSQL",
    "read a table from MySQL": "citește un tabel din MySQL",
    "read a table from SQL Server": "citește un tabel din SQL Server",
    "refresh the agents and tools diagram / presentation page": "împrospătează diagrama de agenți și tool-uri / pagina de prezentare",
    "regenerate / rebuild the framework map or the agents-and-tools visualization": "regenerează / reconstruiește harta framework-ului sau vizualizarea agents-and-tools",
    "render an HTML page to an image / make a blog cover, social card or banner image from HTML; render HTML to a PDF": "randează o pagină HTML ca imagine / fă din HTML o copertă de blog, un card social sau un banner; randează HTML în PDF",
    "run a MySQL query": "rulează o interogare MySQL",
    "run a SQL Server query": "rulează o interogare SQL Server",
    "build a test database from a schema mirror / create the structure of a database from its mirror": "construiește o bază de test dintr-o oglindă a schemei / creează structura unei baze din oglinda ei",
    "copy a subset of rows from one SQL Server database into another": "copiază o parte din rânduri dintr-o bază SQL Server în alta",
    "run a procesio process": "rulează un proces procesio",
    "run procesio against QA / DEV / staging / a client installation": "rulează procesio pe QA / DEV / staging / o instalare de client",
    "switch procesio environment / work on PROCESIO Main-QA / Main-DEV / a client env": "schimbă mediul procesio / lucrează pe PROCESIO Main-QA / Main-DEV / un mediu de client",
    "test / verify a procesio process or resource": "testează / verifică un proces sau o resursă procesio",
    "test a credential connection / test a custom action": "testează o conexiune de credential / testează un custom action",
    "trigger procesio flow": "declanșează un flux procesio",
    "update the framework HTML with the new tools / agents / mechanics": "actualizează HTML-ul framework-ului cu tool-urile / agenții / mecanicile noi",
    "upload / install / delete / list a custom action (.nupkg connector)": "urcă / instalează / șterge / listează un custom action (connector .nupkg)",
    "upload a generated connector to PROCESIO and improve it from the feedback": "urcă un connector generat în PROCESIO și îmbunătățește-l din feedback",
    "validate a process (correctness oracle)": "validează un proces (oracol de corectitudine)",
    "what's the next step for this connector build": "care e următorul pas pentru acest build de connector",
    "which tools or agents changed / still need an RO translation": "ce tool-uri sau agenți s-au schimbat / mai au nevoie de traducere RO",
}
