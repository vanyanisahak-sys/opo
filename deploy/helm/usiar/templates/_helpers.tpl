{{- define "usiar.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "usiar.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "usiar.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
app.kubernetes.io/name: {{ include "usiar.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{- define "usiar.selectorLabels" -}}
app.kubernetes.io/name: {{ include "usiar.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "usiar.serviceAccountName" -}}
{{- if .Values.serviceAccount.create -}}
{{- default (include "usiar.fullname" .) .Values.serviceAccount.name -}}
{{- else -}}
{{- default "default" .Values.serviceAccount.name -}}
{{- end -}}
{{- end -}}

{{- define "usiar.image" -}}
{{- $repository := required "image.repository must be set" .Values.image.repository -}}
{{- if .Values.image.digest -}}
  {{- if not (regexMatch "^sha256:[a-f0-9]{64}$" .Values.image.digest) -}}
    {{- fail "image.digest must be sha256:<64 lowercase hexadecimal characters>" -}}
  {{- end -}}
  {{- printf "%s@%s" $repository .Values.image.digest -}}
{{- else -}}
  {{- printf "%s:%s" $repository .Values.image.tag -}}
{{- end -}}
{{- end -}}

{{- define "usiar.apiEnv" }}
- name: USIAR_API_KEY_PEPPER
  valueFrom:
    secretKeyRef:
      name: {{ .Values.secretName }}
      key: USIAR_API_KEY_PEPPER
- name: USIAR_METRICS_TOKEN
  valueFrom:
    secretKeyRef:
      name: {{ .Values.secretName }}
      key: USIAR_METRICS_TOKEN
- name: USIAR_REDIS_URL
  valueFrom:
    secretKeyRef:
      name: {{ .Values.secretName }}
      key: USIAR_REDIS_URL
- name: USIAR_OBJECT_STORE_ENDPOINT
  value: {{ .Values.objectStore.endpoint | quote }}
- name: USIAR_OBJECT_STORE_REGION
  value: {{ .Values.objectStore.region | quote }}
- name: USIAR_OBJECT_STORE_BUCKET
  value: {{ .Values.objectStore.bucket | quote }}
- name: USIAR_OBJECT_STORE_ACCESS_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.secretName }}
      key: USIAR_OBJECT_STORE_ACCESS_KEY
- name: USIAR_OBJECT_STORE_SECRET_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.secretName }}
      key: USIAR_OBJECT_STORE_SECRET_KEY
- name: USIAR_OBJECT_STORE_SECURE
  value: "true"
- name: USIAR_OBJECT_STORE_SERVER_SIDE_ENCRYPTION
  value: {{ .Values.objectStore.serverSideEncryption | quote }}
- name: USIAR_OTEL_ENABLED
  value: "true"
- name: USIAR_OTEL_EXPORTER_OTLP_ENDPOINT
  value: {{ .Values.observability.otlpEndpoint | quote }}
- name: USIAR_LOG_LEVEL
  value: INFO
- name: USIAR_REQUEST_MAX_BYTES
  value: "1000000"
- name: USIAR_UPLOAD_MAX_BYTES
  value: "104857600"
- name: USIAR_ARCHIVE_MAX_FILES
  value: "50000"
- name: USIAR_ARCHIVE_MAX_UNPACKED_BYTES
  value: "1073741824"
- name: USIAR_JOB_TIMEOUT_SECONDS
  value: "1800"
- name: USIAR_JOB_MAX_RETRIES
  value: "3"
- name: USIAR_RATE_LIMIT_PER_MINUTE
  value: "120"
{{- end }}

{{- define "usiar.workerEnv" }}
- name: USIAR_REDIS_URL
  valueFrom:
    secretKeyRef:
      name: {{ .Values.secretName }}
      key: USIAR_REDIS_URL
- name: USIAR_OBJECT_STORE_ENDPOINT
  value: {{ .Values.objectStore.endpoint | quote }}
- name: USIAR_OBJECT_STORE_REGION
  value: {{ .Values.objectStore.region | quote }}
- name: USIAR_OBJECT_STORE_BUCKET
  value: {{ .Values.objectStore.bucket | quote }}
- name: USIAR_OBJECT_STORE_ACCESS_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.secretName }}
      key: USIAR_OBJECT_STORE_ACCESS_KEY
- name: USIAR_OBJECT_STORE_SECRET_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.secretName }}
      key: USIAR_OBJECT_STORE_SECRET_KEY
- name: USIAR_OBJECT_STORE_SECURE
  value: "true"
- name: USIAR_OBJECT_STORE_SERVER_SIDE_ENCRYPTION
  value: {{ .Values.objectStore.serverSideEncryption | quote }}
- name: USIAR_OTEL_ENABLED
  value: "true"
- name: USIAR_OTEL_EXPORTER_OTLP_ENDPOINT
  value: {{ .Values.observability.otlpEndpoint | quote }}
- name: USIAR_LOG_LEVEL
  value: INFO
- name: USIAR_JOB_TIMEOUT_SECONDS
  value: "1800"
- name: USIAR_JOB_MAX_RETRIES
  value: "3"
{{- end }}

{{- define "usiar.dispatcherEnv" }}
- name: USIAR_REDIS_URL
  valueFrom:
    secretKeyRef:
      name: {{ .Values.secretName }}
      key: USIAR_REDIS_URL
- name: USIAR_OTEL_ENABLED
  value: "true"
- name: USIAR_OTEL_EXPORTER_OTLP_ENDPOINT
  value: {{ .Values.observability.otlpEndpoint | quote }}
- name: USIAR_LOG_LEVEL
  value: INFO
- name: USIAR_JOB_TIMEOUT_SECONDS
  value: "1800"
- name: USIAR_JOB_MAX_RETRIES
  value: "3"
{{- end }}
