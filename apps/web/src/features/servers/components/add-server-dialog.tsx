"use client";

import * as React from "react";
import { toast } from "sonner";

import { Segmented } from "@/components/segmented";
import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Field } from "@/components/ui/label";
import { Hint } from "@/components/hint";
import { errorMessage } from "@/lib/api/errors";
import type { ServerOut } from "@/lib/api/types";

import { useCreateServer } from "../api";

/** Register a server: where it is, and how DeployOne logs in. Verifying happens next. */
export function AddServerDialog({ open, onOpenChange, onCreated }: { open: boolean; onOpenChange: (o: boolean) => void; onCreated: (s: ServerOut) => void }) {
  const create = useCreateServer();
  const [name, setName] = React.useState("");
  const [host, setHost] = React.useState("");
  const [port, setPort] = React.useState("22");
  const [username, setUsername] = React.useState("root");
  const [keyMode, setKeyMode] = React.useState<"generated" | "provided">("generated");
  const [privateKey, setPrivateKey] = React.useState("");
  const [baseDomain, setBaseDomain] = React.useState("");
  const [labels, setLabels] = React.useState("");

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    create.mutate(
      {
        name: name.trim(),
        host: host.trim(),
        port: Number(port) || 22,
        username: username.trim(),
        private_key: keyMode === "provided" ? privateKey : null,
        base_domain: baseDomain.trim() || null,
        labels: labels.split(",").map((l) => l.trim()).filter(Boolean),
      },
      {
        onSuccess: (s) => {
          toast.success(`${s.name} registered. Authorize its key, then verify.`);
          onOpenChange(false);
          onCreated(s);
        },
      },
    );
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <form onSubmit={submit}>
          <DialogHeader>
            <DialogTitle>Register a server</DialogTitle>
            <DialogDescription>
              Any Linux machine you can SSH into. DeployOne starts Docker, installs its agent and a proxy; you never write Docker, Nginx or TLS config.
            </DialogDescription>
          </DialogHeader>
          <DialogBody className="grid gap-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Name" htmlFor="srv-name">
                <Input id="srv-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="edge-2" required />
              </Field>
              <Field label="Address" htmlFor="srv-host" hint="IP or DNS name">
                <Input id="srv-host" value={host} onChange={(e) => setHost(e.target.value)} placeholder="203.0.113.24" required />
              </Field>
              <Field label="SSH port" htmlFor="srv-port">
                <Input id="srv-port" inputMode="numeric" value={port} onChange={(e) => setPort(e.target.value)} />
              </Field>
              <Field label="User" htmlFor="srv-user" hint="root, or a user with passwordless sudo">
                <Input id="srv-user" value={username} onChange={(e) => setUsername(e.target.value)} />
              </Field>
            </div>
            <Field label="SSH key">
              <Segmented
                ariaLabel="SSH key"
                value={keyMode}
                onChange={setKeyMode}
                options={[
                  { value: "generated", label: "Generate a key for me" },
                  { value: "provided", label: "Use my private key" },
                ]}
              />
            </Field>
            {keyMode === "provided" && (
              <Field label="Private key" htmlFor="srv-key" hint="Unencrypted OpenSSH or PEM. Sealed at rest, never shown again.">
                <textarea
                  id="srv-key"
                  value={privateKey}
                  onChange={(e) => setPrivateKey(e.target.value)}
                  rows={5}
                  className="w-full rounded-lg bg-muted px-3 py-2 font-mono text-[12px] outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  placeholder="Paste an OpenSSH or PEM private key"
                  required
                />
              </Field>
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Base domain" htmlFor="srv-domain" labelExtra={<Hint term="baseDomain" />} hint="Optional">
                <Input id="srv-domain" value={baseDomain} onChange={(e) => setBaseDomain(e.target.value)} placeholder="apps.example.com" />
              </Field>
              <Field label="Labels" htmlFor="srv-labels" hint="Comma separated, optional">
                <Input id="srv-labels" value={labels} onChange={(e) => setLabels(e.target.value)} placeholder="eu-west, production" />
              </Field>
            </div>
            {create.isError && <p className="text-[13px] text-danger">{errorMessage(create.error)}</p>}
          </DialogBody>
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={create.isPending}>
              {create.isPending ? "Registering..." : "Register server"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
