import { logger } from "@faultline/service-kit";
import { Inject, Injectable } from "@nestjs/common";
import { Redis } from "ioredis";

import { CONFIG, type Config } from "../config.js";
import { REDIS } from "../infra/infra.module.js";
import type { Item } from "./inventory.types.js";

const key = (sku: string) => `inventory:item:${sku}`;
const ALL = "inventory:items:all";

/**
 * Cache-aside for item reads. Redis failures never fail a request: reads fall back to
 * Postgres and the error is logged, which is what a degraded cache looks like in production.
 */
@Injectable()
export class ItemCache {
  constructor(
    @Inject(REDIS) private readonly redis: Redis,
    @Inject(CONFIG) private readonly config: Config,
  ) {}

  async get(sku: string): Promise<Item | undefined> {
    return this.read(key(sku));
  }
  async set(item: Item): Promise<void> {
    await this.write(key(item.sku), item);
  }
  async getAll(): Promise<Item[] | undefined> {
    return this.read(ALL);
  }
  async setAll(items: Item[]): Promise<void> {
    await this.write(ALL, items);
  }

  async invalidate(skus: string[]): Promise<void> {
    try {
      await this.redis.del(ALL, ...skus.map(key));
    } catch (err) {
      logger.warn({ err }, "cache invalidation failed");
    }
  }

  private async read<T>(k: string): Promise<T | undefined> {
    try {
      const raw = await this.redis.get(k);
      return raw ? (JSON.parse(raw) as T) : undefined;
    } catch (err) {
      logger.warn({ err }, "cache read failed, falling back to postgres");
      return undefined;
    }
  }

  private async write(k: string, value: unknown): Promise<void> {
    try {
      await this.redis.set(k, JSON.stringify(value), "EX", this.config.CACHE_TTL_SECONDS);
    } catch (err) {
      logger.warn({ err }, "cache write failed");
    }
  }
}
