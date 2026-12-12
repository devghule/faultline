{{/*
lib.app renders one component: a Deployment (or a StatefulSet when .app.storage is set)
and a ClusterIP Service for its ports.

  include "lib.app" (dict "root" $ "name" "order-service" "app" $values)

app fields: image, command, args, ports [{name, port}], env {K: V}, secretEnv [secret names],
probe {path, port, readyPath?} or {exec}, initContainers [raw], volumes [{name, configMap|secret, mountPath, subPath?}],
serviceAccount, terminationGracePeriodSeconds, storage {size, mountPath}, rollout {analysisTemplate, version, pause}, resources, replicas, podLabels, securityContext, serviceAliases.
*/}}
{{- /* lib.image (dict "root" $ "name" "faultline-api"): registry/name:tag, plus @digest when the
deploy workflow recorded one in image.digests (tags can be re-pushed, digests cannot). */}}
{{- define "lib.image" -}}
{{ .root.Values.image.registry }}/{{ .name }}:{{ .root.Values.image.tag }}
{{- with (index (.root.Values.image.digests | default dict) .name) }}@{{ . }}{{ end }}
{{- end }}

{{- define "lib.labels" -}}
app.kubernetes.io/name: {{ .name }}
app.kubernetes.io/part-of: {{ .root.Chart.Name }}
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
{{- end }}

{{- define "lib.app" -}}
{{- $root := .root -}}
{{- $name := .name -}}
{{- $app := .app -}}
{{- $kind := ternary "StatefulSet" "Deployment" (hasKey $app "storage") -}}
{{- if $app.rollout }}{{ $kind = "Rollout" }}{{ end -}}
apiVersion: {{ ternary "argoproj.io/v1alpha1" "apps/v1" (eq $kind "Rollout") }}
kind: {{ $kind }}
metadata:
  name: {{ $name }}
  labels: {{- include "lib.labels" (dict "root" $root "name" $name) | nindent 4 }}
spec:
  replicas: {{ $app.replicas | default 1 }}
  {{- if eq $kind "StatefulSet" }}
  serviceName: {{ $name }}
  {{- else if eq $kind "Rollout" }}
  {{- /* Canary (ADR 0010): half the pods on the new version while Prometheus checks its
  error rate; the analysis failing aborts and rolls back. */}}
  strategy:
    canary:
      analysis:
        templates:
          - templateName: {{ $app.rollout.analysisTemplate }}
        startingStep: 1
        args:
          - name: service
            value: {{ $name }}
          - name: version
            value: {{ $app.rollout.version | quote }}
      steps:
        - setWeight: 50
        - pause: { duration: {{ $app.rollout.pause | default "3m" }} }
        - setWeight: 100
  {{- else }}
  strategy:
    type: {{ ternary "Recreate" "RollingUpdate" (default false $app.recreate) }}
  {{- end }}
  selector:
    matchLabels:
      app.kubernetes.io/name: {{ $name }}
  template:
    metadata:
      labels:
        app.kubernetes.io/name: {{ $name }}
        {{- with $app.podLabels }}{{ toYaml . | nindent 8 }}{{ end }}
      annotations:
        {{- /* restart pods when mounted config changes */}}
        checksum/config: {{ toJson $app | sha256sum | trunc 16 }}
    spec:
      enableServiceLinks: false
      {{- with $app.terminationGracePeriodSeconds }}
      terminationGracePeriodSeconds: {{ . }}
      {{- end }}
      {{- with $root.Values.priorityClassName }}
      priorityClassName: {{ . }}
      {{- end }}
      {{- with $app.serviceAccount }}
      serviceAccountName: {{ . }}
      {{- end }}
      {{- with $app.podSecurityContext }}
      securityContext: {{- toYaml . | nindent 8 }}
      {{- end }}
      {{- with $app.initContainers }}
      initContainers: {{- toYaml . | nindent 8 }}
      {{- end }}
      containers:
        - name: {{ $name }}
          image: {{ $app.image }}
          imagePullPolicy: IfNotPresent
          {{- with $app.command }}
          command: {{- toYaml . | nindent 12 }}
          {{- end }}
          {{- with $app.args }}
          args: {{- toYaml . | nindent 12 }}
          {{- end }}
          {{- with $app.ports }}
          ports:
            {{- range . }}
            - name: {{ .name }}
              containerPort: {{ .port }}
            {{- end }}
          {{- end }}
          {{- if or $app.env $app.secretEnv }}
          {{- with $app.env }}
          env:
            {{- range $k, $v := . }}
            - name: {{ $k }}
              value: {{ $v | toString | quote }}
            {{- end }}
          {{- end }}
          {{- with $app.secretEnv }}
          envFrom:
            {{- range . }}
            - secretRef:
                name: {{ . }}
            {{- end }}
          {{- end }}
          {{- end }}
          {{- with $app.probe }}
          readinessProbe:
            {{- if .exec }}
            exec:
              command: {{- toYaml .exec | nindent 16 }}
            {{- else }}
            httpGet:
              path: {{ .readyPath | default .path }}
              port: {{ .port }}
            {{- end }}
            periodSeconds: 5
            failureThreshold: 6
          livenessProbe:
            {{- if .exec }}
            exec:
              command: {{- toYaml .exec | nindent 16 }}
            {{- else }}
            httpGet:
              path: {{ .path }}
              port: {{ .port }}
            {{- end }}
            initialDelaySeconds: {{ .initialDelay | default 30 }}
            periodSeconds: 15
            failureThreshold: 6
          {{- end }}
          resources: {{- toYaml ($app.resources | default (dict "requests" (dict "cpu" "20m" "memory" "64Mi"))) | nindent 12 }}
          {{- with $app.securityContext }}
          securityContext: {{- toYaml . | nindent 12 }}
          {{- end }}
          {{- if or $app.volumes $app.storage }}
          volumeMounts:
            {{- range $app.volumes }}
            - name: {{ .name }}
              mountPath: {{ .mountPath }}
              {{- with .subPath }}
              subPath: {{ . }}
              {{- end }}
              readOnly: true
            {{- end }}
            {{- with $app.storage }}
            - name: data
              mountPath: {{ .mountPath }}
            {{- end }}
          {{- end }}
      {{- with $app.volumes }}
      volumes:
        {{- range . }}
        - name: {{ .name }}
          {{- if .configMap }}
          configMap:
            name: {{ .configMap }}
          {{- else }}
          secret:
            secretName: {{ .secret }}
          {{- end }}
        {{- end }}
      {{- end }}
  {{- with $app.storage }}
  volumeClaimTemplates:
    - metadata:
        name: data
      spec:
        accessModes: [ReadWriteOnce]
        resources:
          requests:
            storage: {{ .size }}
  {{- end }}
{{- if $app.ports }}
---
apiVersion: v1
kind: Service
metadata:
  name: {{ $name }}
  labels: {{- include "lib.labels" (dict "root" $root "name" $name) | nindent 4 }}
spec:
  selector:
    app.kubernetes.io/name: {{ $name }}
  ports:
    {{- range $app.ports }}
    - name: {{ .name }}
      port: {{ .port }}
      targetPort: {{ .port }}
    {{- end }}
{{- end }}
{{- range $alias := $app.serviceAliases }}
---
{{- /* Extra Service names for the same pods (e.g. Toxiproxy's inventory-cache). */}}
apiVersion: v1
kind: Service
metadata:
  name: {{ $alias.name }}
spec:
  selector:
    app.kubernetes.io/name: {{ $name }}
  ports:
    - name: {{ $alias.name }}
      port: {{ $alias.port }}
      targetPort: {{ $alias.port }}
{{- end }}
{{- end }}

{{- define "lib.externalName" -}}
{{- /* A local Service name that points at a Service in another namespace, so shared
config files can keep their compose hostnames (e.g. otel-collector:4317). */}}
apiVersion: v1
kind: Service
metadata:
  name: {{ .name }}
spec:
  type: ExternalName
  externalName: {{ .target }}
{{- end }}
