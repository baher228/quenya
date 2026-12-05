import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  PREFETCH_CACHE_SIZE, isPrefetched, prefetchImage, prefetchImages,
  resetImagePrefetch, setImageFactory,
} from "./imagePrefetch";

type FakeImage = {
  src: string;
  decoding: string;
  referrerPolicy: string;
  attributes: Record<string, string>;
  setAttribute: (name: string, value: string) => void;
  decode: () => Promise<void>;
};

let created: FakeImage[] = [];
let failing = new Set<string>();

function fakeImage(): FakeImage {
  const image: FakeImage = {
    src: "",
    decoding: "",
    referrerPolicy: "",
    attributes: {},
    setAttribute(name, value) { image.attributes[name] = value; },
    decode: () => (failing.has(image.src) ? Promise.reject(new Error("broken")) : Promise.resolve()),
  };
  created.push(image);
  return image;
}

beforeEach(() => {
  created = [];
  failing = new Set();
  resetImagePrefetch();
  setImageFactory(() => fakeImage() as unknown as HTMLImageElement);
});

afterEach(() => setImageFactory(null));

describe("prefetchImage", () => {
  it("fetches and decodes once per URL, without a referrer", async () => {
    await expect(prefetchImage("https://cdn.example/a.jpg")).resolves.toBe(true);
    await prefetchImage("https://cdn.example/a.jpg");
    expect(created).toHaveLength(1);
    expect(created[0]).toMatchObject({ src: "https://cdn.example/a.jpg", decoding: "async", referrerPolicy: "no-referrer" });
  });

  it("gives the next card high priority and the rest low", () => {
    prefetchImages(["https://cdn.example/1.jpg", "", "https://cdn.example/2.jpg"]);
    expect(created.map(image => image.attributes.fetchpriority)).toEqual(["high", "low"]);
  });

  it("forgets a failed image so it can be retried", async () => {
    failing.add("https://cdn.example/broken.jpg");
    await expect(prefetchImage("https://cdn.example/broken.jpg")).resolves.toBe(false);
    expect(isPrefetched("https://cdn.example/broken.jpg")).toBe(false);
  });

  it("evicts the least recently used entry past the cache size", () => {
    for (let index = 0; index < PREFETCH_CACHE_SIZE; index += 1) {
      void prefetchImage(`https://cdn.example/${index}.jpg`);
    }
    void prefetchImage("https://cdn.example/0.jpg");
    void prefetchImage("https://cdn.example/new.jpg");
    expect(isPrefetched("https://cdn.example/0.jpg")).toBe(true);
    expect(isPrefetched("https://cdn.example/1.jpg")).toBe(false);
    expect(isPrefetched("https://cdn.example/new.jpg")).toBe(true);
  });
});
