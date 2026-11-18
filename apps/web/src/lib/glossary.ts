/** Plain-words explanations for DeployOne vocabulary, shown as inline hints. */
export const GLOSSARY = {
  confirmation:
    "A production release is never started in one click. It is described exactly (image digest, server, domains, configuration), then the same person confirms it with a one-time token. If anything changes in between, the confirmation is refused.",
  digest:
    "A SHA-256 fingerprint of everything the release covers. You send it back when you confirm, so what runs is exactly what you saw.",
  agent:
    "A small program DeployOne installs on your server. It only connects out to DeployOne and runs a fixed list of signed operations: pull an image, start or stop a container, route a domain.",
  healthCheck:
    "Before a release receives any traffic, its container must answer this path with a success status. If it does not, the release fails and the previous one keeps serving.",
  rollback:
    "Starts an earlier release again from its image, routes traffic back to it and stops the release it replaces.",
  baseDomain:
    "A wildcard DNS name pointing at this server (for example *.apps.example.com). Every environment on it gets a hostname automatically.",
  secret:
    "Stored encrypted, never shown again, only given to the running container (never to the build), and replaced by [secret:NAME] in every log line.",
  buildTime: "Also passed to docker build as a build argument. Only for values that are not secret.",
  autoDeploy: "Every push to this branch builds and deploys automatically. Production can never auto-deploy.",
} as const;

export type GlossaryKey = keyof typeof GLOSSARY;
