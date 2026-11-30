# PROCESIO API reference - symbol index

**Generated** from `endpoints/*.md` by `procesio-release api-docs-sync` (ai-ready 1ab5d7a 2026-11-27). **Do not hand-edit** - regenerate.

> **Why this exists.** This directory documents 302 endpoints and was written for an agent to read, yet behaviour defined here has been re-measured with live probes more than once. A definition is cheaper than a probe and leaves no residue.

> **Grep this file before designing a probe.** If a symbol is listed, the answer is already written down.

## Enums (7)

| enum | defined at | values |
|---|---|---|
| **`ActionStatus`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:975` | `NONE`=1 · `STARTING`=10 · `INPUT_DONE`=15 · `EXECUTED`=20 · `FOREACH_ITERATION_DONE`=30 · `CALL_SUBPROCESS_CHILD_STARTED`=35 · `CALL_SUBPROCESS_CHILD_FINISHED`=36 · `OUTPUT_DONE`=40 · `ERROR`=90 |
| **`DebuggerOperationType`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:943` | `RESUME`=0 · `STEP`=1 |
| **`FlowDataRetentionType`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:959` | `Never`=0 · `AtEndOfRuntime`=1 · `AtMoveToHistory`=2 |
| **`FlowStatus`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:924` | `STATUS_NONE`=1 · `INACTIVE`=5 · `STATUS_STOP_BY_USER`=6 · `STATUS_INITIALIZING`=15 · `STATUS_DISPATCHED_ACTIONS`=20 · `STATUS_RUNNING`=30 · `STATUS_RUNNING_WITH_ERRORS`=40 · `BREAK_POINT`=45 · `STATUS_FINISH`=50 · `STATUS_TEMPORARY_WAITING`=60 |
| **`ProcessTimeSpanFilterType`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:939` | `LastHour`=1 · `Last24Hours`=2 · `Last3Days`=3 · `Last7Days`=4 · `Last30Days`=5 · `ThisMonth`=6 · `ThisQuarter`=7 · `ThisYear`=8 · `LastMonth`=9 · `LastQuarter`=10 · `Last3Months`=11 · `Last6Months`=12 · `LastYear`=13 · `CertainMonth`=14 |
| **`VariableOrientation`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:950` | `INPUT`=10 · `PROCESS`=20 · `OUTPUT`=30 · `AUTO`=50 |
| **`WebhookVariableType`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:967` | `Header`=1 · `Query`=2 · `Body`=3 |

## DTOs (176)

| DTO | defined at |
|---|---|
| **`AccessTokenErrorResponse`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:507` |
| **`AccessTokenRequestDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:488` |
| **`AccessTokenResponse`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:498` |
| **`AcknowledgeUserNotificationDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/15-notifications-apikeys-transport.md:196` |
| **`ActionAttributeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:516` |
| **`ActionDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:724` |
| **`ActionNodeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:330` |
| **`ActionPrototypeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:336` |
| **`ActionTabDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:389` |
| **`ApiErrorResponse`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1342` |
| **`ApiKeyDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/15-notifications-apikeys-transport.md:204` |
| **`AuthenticateUserDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:622` |
| **`AuthenticationTokenResponseDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:639` |
| **`AuthorizationConnection`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:493` |
| **`BaseActionGroupingDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:433` |
| **`BaseActionNodeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:319` |
| **`BaseDataTypeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/10-datastore.md:484` |
| **`BaseDocumentTemplateDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/08-documents.md:122` |
| **`BaseFlowDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:677` |
| **`BaseFlowInstanceDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:666` |
| **`BaseFlowTemplateDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:650` |
| **`BaseScheduleDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:902` |
| **`BaseSubscriptionDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/13-subscriptions-resources-analytics.md:398` |
| **`BaseTestActionDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:482` |
| **`BaseUserPermissionsDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:703` |
| **`BaseWebhookDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/14-webhooks.md:272` |
| **`BasicFormTemplateDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1020` |
| **`BreakPointDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:790` |
| **`ConnectorActionRequestDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:445` |
| **`ConnectorActionResponseDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:455` |
| **`ConnectorControlValueDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:470` |
| **`CreateDataTypeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/11-datatypes.md:285` |
| **`CreatePublicSigningEnvelopeFromTemplateDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1265` |
| **`CreateSigningEnvelopeFromTemplateDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1257` |
| **`CreateWorkspaceDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:724` |
| **`CredentialsPropertyConditionDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:448` |
| **`CredentialsPropertyDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:415` |
| **`CredentialsPropertyOptionDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:427` |
| **`CredentialsTableDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:513` |
| **`CredentialsVerbDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:482` |
| **`CustomResponseDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:833` |
| **`CustomUrlDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1299` |
| **`CustomUrlEntityType`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1417` |
| **`CustomUrlType`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1410` |
| **`DataAttributeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/10-datastore.md:455` |
| **`DataModelDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/10-datastore.md:476` |
| **`DataRetentionPolicyDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:848` |
| **`DataStoreColumnDefinitionDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/10-datastore.md:325` |
| **`DataStoreCsvJobResponseDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/10-datastore.md:448` |
| **`DataStoreDeleteRowsRequestDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1134` |
| **`DataStoreFromDataModelDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/10-datastore.md:368` |
| **`DataStoreFromJsonDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/10-datastore.md:375` |
| **`DataStoreGetRowsRequestDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/10-datastore.md:408` |
| **`DataStoreInsertRowsRequestDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1121` |
| **`DataStoreMetadataDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/10-datastore.md:337` |
| **`DataStoreMetadataResponseDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/10-datastore.md:345` |
| **`DataStoreModifyColumnDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/10-datastore.md:356` |
| **`DataStoreRowsAffectedDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/10-datastore.md:404` |
| **`DataStoreUpdateRowsRequestDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1127` |
| **`DataStoreViewerResponseDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/10-datastore.md:382` |
| **`DataTypeFileDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/11-datatypes.md:318` |
| **`DataTypeTransferDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/11-datatypes.md:299` |
| **`DataTypeUpdateDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/11-datatypes.md:304` |
| **`DebuggerOperationDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:880` |
| **`DecisionDataType`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:567` |
| **`DecisionMatrixRule`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:558` |
| **`DetailedActionGroupingDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:441` |
| **`DetailedActionTemplateDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:361` |
| **`DetailedScheduleDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:889` |
| **`DetailedTestActionRequestDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:475` |
| **`DocumentTemplateDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/08-documents.md:105` |
| **`DocumentVariableDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/08-documents.md:143` |
| **`EEAnalyticsStatsType`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/13-subscriptions-resources-analytics.md:445` |
| **`ErrorPayload`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:536` |
| **`ExportEntitiesDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/15-notifications-apikeys-transport.md:219` |
| **`ExtendedCredentialsPropertyOptionDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:433` |
| **`FlowInstanceResponseDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:634` |
| **`FlowTemplateRequestDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:606` |
| **`FlowTemplateResponseDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:619` |
| **`FormApplicationDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1031` |
| **`FormApplicationImageDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1049` |
| **`FormApplicationImageSource`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1403` |
| **`FormApplicationState`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1396` |
| **`FormApplicationType`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1389` |
| **`FormAssigneeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1078` |
| **`FormAssigneeType`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1380` |
| **`FormChain`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1361` |
| **`FormChainDataModel`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1102` |
| **`FormDataStoreQueryDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:954` |
| **`FormDataStoreQueryRunRequestDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:995` |
| **`FormFileDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1066` |
| **`FormNextStepDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1058` |
| **`FormStage`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1354` |
| **`FormStatus`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1374` |
| **`FormSubmitterDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1095` |
| **`FormTemplateDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:935` |
| **`FormType`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1368` |
| **`FormUserDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1087` |
| **`GenerateDataTypeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/11-datatypes.md:312` |
| **`GetConnectionId`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/16-realtime-signalr.md:48` |
| **`GetFormDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:899` |
| **`GetSigningEnvelopeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1140` |
| **`HandshakeConfigDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/14-webhooks.md:304` |
| **`ICustomUrlModel`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/12-custom-urls.md:317` |
| **`IdentifyRequestDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:678` |
| **`LaunchFlowPayload`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:588` |
| **`LayoutDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:444` |
| **`LimitsDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:417` |
| **`NotificationDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:858` |
| **`OwnershipAuditDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:692` |
| **`Pagination`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:529` |
| **`ParametersDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:763` |
| **`ParameterVariableDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:771` |
| **`ParentFlowDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:840` |
| **`PayloadVariable`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:870` |
| **`PermissionsDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:379` |
| **`PortDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:749` |
| **`PrivateDataTypeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/11-datatypes.md:292` |
| **`PropertyDependencyDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:421` |
| **`PropertyEventDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:796` |
| **`PublicSigningEnvelopeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1275` |
| **`RefreshTokenRequestDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:631` |
| **`RefundReasonDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/13-subscriptions-resources-analytics.md:391` |
| **`RestrictedDataStoreMetadataDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/10-datastore.md:361` |
| **`RestrictedDocumentTemplateDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/08-documents.md:132` |
| **`RunFlowPayload`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:789` |
| **`ScheduleVariableDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:911` |
| **`SetFormDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:919` |
| **`SetSigningEnvelopeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1207` |
| **`SigningConflictResponse`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1292` |
| **`SigningDeclineDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1251` |
| **`SigningDocumentDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1162` |
| **`SigningEffectiveStatus`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1426` |
| **`SigningPartyDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1191` |
| **`SigningPartyStatus`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1437` |
| **`SigningSessionDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1216` |
| **`SigningSpotDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1174` |
| **`SigningSpotPlacementDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1241` |
| **`SigningSpotType`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1446` |
| **`SigningTemplateDocumentDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1282` |
| **`SimpleActionGroupingDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:437` |
| **`SimpleActionNodeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:323` |
| **`SimpleActionTemplateDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:344` |
| **`SimpleEmailDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:698` |
| **`SimpleWorkspaceDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:717` |
| **`SubmitSignatureDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/07-forms.md:1233` |
| **`SubscriptionDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/13-subscriptions-resources-analytics.md:421` |
| **`SubscriptionOptions`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/13-subscriptions-resources-analytics.md:430` |
| **`SubWorkspaceNameChangeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:763` |
| **`TableHeaderDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:518` |
| **`TabPropertyDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:395` |
| **`TestActionDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:485` |
| **`UpdatePasswordDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:692` |
| **`UpdateUserDetailsDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:672` |
| **`UpdateWorkspaceDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:734` |
| **`UPDefaultWorkspaceDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:714` |
| **`UserDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:654` |
| **`UserExtraDataDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:667` |
| **`UserGuideDTO`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/05-actions.md:385` |
| **`UserPasswordDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:684` |
| **`UserPermissionsDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:711` |
| **`UserPropertyDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:778` |
| **`ValidationDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/09-credentials.md:439` |
| **`VariableAttributeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:781` |
| **`VariableDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:708` |
| **`WebhookCustomResponseDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/14-webhooks.md:275` |
| **`WebhookDataModelDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/14-webhooks.md:283` |
| **`WebhookDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/14-webhooks.md:253` |
| **`WebhookInstanceDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:807` |
| **`WebhookListenDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/14-webhooks.md:290` |
| **`WebhookPayloadModel`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/14-webhooks.md:332` |
| **`WebhookRulesDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:824` |
| **`WebhookVariableDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/04-processes.md:817` |
| **`WorkspaceNameChangeDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:757` |
| **`WorkspaceNameSyncReportDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:745` |
| **`WorkspaceOptionsSettingDto`** | `tools/procesio/docs_info/API-DOCUMENTATION/endpoints/03-auth-users-workspaces.md:770` |
