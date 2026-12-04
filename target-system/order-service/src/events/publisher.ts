import { logger } from "@faultline/service-kit";
import { Inject, Injectable, type OnApplicationShutdown } from "@nestjs/common";
import amqp from "amqplib";

import { CONFIG, type Config } from "../config.js";

export const ORDERS_EXCHANGE = "orders";

export interface OutgoingMessage {
  routingKey: string;
  messageId: string;
  body: unknown;
  timestamp: Date;
}

/**
 * Publishes with publisher confirms. The connection is opened lazily and dropped on any error;
 * the outbox relay simply tries again on its next tick, so broker outages self-heal.
 */
@Injectable()
export class EventPublisher implements OnApplicationShutdown {
  private connection: amqp.ChannelModel | undefined;
  private channel: amqp.ConfirmChannel | undefined;
  private connecting: Promise<amqp.ConfirmChannel> | undefined;

  constructor(@Inject(CONFIG) private readonly config: Config) {}

  get connected(): boolean {
    return this.channel !== undefined;
  }

  async publish(msg: OutgoingMessage): Promise<void> {
    const channel = await this.getChannel();
    channel.publish(ORDERS_EXCHANGE, msg.routingKey, Buffer.from(JSON.stringify(msg.body)), {
      persistent: true,
      contentType: "application/json",
      messageId: msg.messageId,
      timestamp: Math.floor(msg.timestamp.getTime() / 1000),
      type: msg.routingKey,
    });
    await channel.waitForConfirms();
  }

  async onApplicationShutdown(): Promise<void> {
    await this.connection?.close().catch(() => undefined);
  }

  private async getChannel(): Promise<amqp.ConfirmChannel> {
    if (this.channel) return this.channel;
    this.connecting ??= this.connect().finally(() => {
      this.connecting = undefined;
    });
    return this.connecting;
  }

  private async connect(): Promise<amqp.ConfirmChannel> {
    const connection = await amqp.connect(this.config.RABBITMQ_URL, { timeout: 2000 });
    const reset = (err?: Error) => {
      if (err) logger.warn({ err }, "rabbitmq connection lost");
      this.connection = undefined;
      this.channel = undefined;
    };
    connection.on("error", reset);
    connection.on("close", () => {
      reset();
    });
    const channel = await connection.createConfirmChannel();
    channel.on("error", reset);
    await channel.assertExchange(ORDERS_EXCHANGE, "topic", { durable: true });
    this.connection = connection;
    this.channel = channel;
    logger.info("rabbitmq publisher connected");
    return channel;
  }
}
