import { createServer, type IncomingMessage, type Server } from "node:http";
import type { AddressInfo } from "node:net";

import pg from "pg";

export interface Deps {
  databaseUrl: string;
  rabbitmqUrl: string;
  stop: () => Promise<void>;
}

/** Real Postgres and RabbitMQ: Testcontainers in CI, or TEST_DATABASE_URL + TEST_RABBITMQ_URL locally. */
export async function startDeps(): Promise<Deps> {
  const { TEST_DATABASE_URL, TEST_RABBITMQ_URL } = process.env;
  if (TEST_DATABASE_URL && TEST_RABBITMQ_URL) {
    const client = new pg.Client({ connectionString: TEST_DATABASE_URL });
    await client.connect();
    await client.query("DROP SCHEMA public CASCADE; CREATE SCHEMA public;");
    await client.end();
    return { databaseUrl: TEST_DATABASE_URL, rabbitmqUrl: TEST_RABBITMQ_URL, stop: async () => {} };
  }
  const { PostgreSqlContainer } = await import("@testcontainers/postgresql");
  const { RabbitMQContainer } = await import("@testcontainers/rabbitmq");
  const [postgres, rabbit] = await Promise.all([
    new PostgreSqlContainer("postgres:17-alpine").start(),
    new RabbitMQContainer("rabbitmq:4.1-alpine").start(),
  ]);
  return {
    databaseUrl: postgres.getConnectionUri(),
    rabbitmqUrl: rabbit.getAmqpUrl(),
    stop: async () => {
      await Promise.all([postgres.stop(), rabbit.stop()]);
    },
  };
}

export interface StubResponse {
  status: number;
  body?: unknown;
}

/** Programmable HTTP stand-in for a downstream service; records every request. */
export class StubService {
  readonly calls: { method: string; path: string; body: unknown }[] = [];
  private routes = new Map<string, (body: unknown) => StubResponse>();
  private server: Server | undefined;

  on(method: string, path: string, handler: (body: unknown) => StubResponse): this {
    this.routes.set(`${method} ${path}`, handler);
    return this;
  }

  reset(): void {
    this.calls.length = 0;
    this.routes.clear();
  }

  callsTo(method: string, prefix: string): number {
    return this.calls.filter((c) => c.method === method && c.path.startsWith(prefix)).length;
  }

  async start(): Promise<string> {
    const server = createServer((req, res) => {
      void readJson(req).then((body) => {
        const path = req.url ?? "/";
        this.calls.push({ method: req.method ?? "GET", path, body });
        const route = [...this.routes].find(([key]) => {
          const [m, p] = key.split(" ");
          return m === req.method && p !== undefined && path.startsWith(p);
        });
        const out = route ? route[1](body) : { status: 404 };
        res.writeHead(out.status, { "content-type": "application/json" });
        res.end(out.body === undefined ? "" : JSON.stringify(out.body));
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
      resolve(data ? JSON.parse(data) : undefined);
    });
  });
}
