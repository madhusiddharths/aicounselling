// src/lib/mongo.ts
import { MongoClient, Db, Collection, type Document } from 'mongodb';

// Global promise cache (Next.js hot-reload safe)
declare global {

  var _mongoClientPromise: Promise<MongoClient> | undefined;
}

/** Connect on first use, so `next build` doesn't need the database. */
function getClient(): Promise<MongoClient> {
  if (!global._mongoClientPromise) {
    const uri = process.env.MONGODB_URI;
    if (!uri) throw new Error('MONGODB_URI is not set');
    global._mongoClientPromise = new MongoClient(uri, { maxPoolSize: 5 }).connect().catch((err) => {
      global._mongoClientPromise = undefined; // let the next request try again
      throw err;
    });
  }
  return global._mongoClientPromise;
}

/** Get the database instance. */
export async function getDb(): Promise<Db> {
  const c = await getClient();
  return c.db(process.env.MONGO_DB ?? 'coach');
}

/** Get a strongly-typed collection. */
export async function getCollection<TSchema extends Document>(
  name: string,
): Promise<Collection<TSchema>> {
  const db = await getDb();
  return db.collection<TSchema>(name);
}
