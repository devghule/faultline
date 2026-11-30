import { createServer, type IncomingMessage, type Server } from "node:http";
import type { AddressInfo } from "node:net";

import pg from "pg";

export interface Db {
  databaseUrl: string;
  stop: () => Promise<void>;
}

/** Real Postgres: Testcontainers in CI, or TEST_DATABASE_URL locally (wiped first). */
export async function startPostgres(): Promise<Db> {
  const { TEST_DATABASE_URL } = process.env;
  if (TEST_DATABASE_URL) {
    const client = new pg.Client({ connectionString: TEST_DATABASE_URL });
    await client.connect();
    await client.query("DROP SCHEMA public CASCADE; CREATE SCHEMA public;");
    await client.end();
    return { databaseUrl: TEST_DATABASE_URL, stop: async () => {} };
  }
  const { PostgreSqlContainer } = await import("@testcontainers/postgresql");
  const container = await new PostgreSqlContainer("postgres:17-alpine").start();
  return {
    databaseUrl: container.getConnectionUri(),
    stop: async () => {
      await container.stop();
    },
  };
}

export type GatewayMode = "approve" | "decline" | "error" | "hang";

/** Programmable stand-in for the payment gateway, recording every charge it receives. */
export class StubGateway {
  mode: GatewayMode = "approve";
  delayMs = 0;
  readonly calls: { reference: string; amountCents: number }[] = [];
  private server: Server | undefined;

  async start(): Promise<string> {
    const server = createServer((req, res) => {
      void readJson(req).then(async (body) => {
        this.calls.push(body as { reference: string; amountCents: number });
        if (this.mode === "hang") return; // never answer: the client must time out
        await new Promise((r) => setTimeout(r, this.delayMs));
        if (this.mode === "error") {
          res.writeHead(500).end();
          return;
        }
        const ref = (body as { reference: string }).reference;
        res.writeHead(201, { "content-type": "application/json" }).end(
          JSON.stringify(
            this.mode === "decline"
              ? {
                  reference: ref,
                  status: "declined",
                  gatewayRef: `gw_${ref}`,
                  declineReason: "card_declined",
                }
              : { reference: ref, status: "approved", gatewayRef: `gw_${ref}` },
          ),
        );
      });
    });
    this.server = server;
    await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
    return `http://127.0.0.1:${String((server.address() as AddressInfo).port)}`;
  }

  async stop(): Promise<void> {
    this.server?.closeAllConnections();
    await new Promise((r) => this.server?.close(r));
  }
}

function readJson(req: IncomingMessage): Promise<unknown> {
  return new Promise((resolve) => {
    let data = "";
    req.on("data", (c: Buffer) => {
      data += c.toString();
    });
    req.on("end", () => {
      resolve(data ? JSON.parse(data) : {});
    });
  });
}
