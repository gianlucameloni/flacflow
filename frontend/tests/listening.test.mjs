import test from "node:test";
import assert from "node:assert/strict";
import { chancePercent } from "../src/audio/abx.ts";
import { blockEnergies, integratedLufs } from "../src/audio/loudness.ts";

test("ABX tail includes the observed score",()=>{
 assert.equal(chancePercent(0,10),100);
 assert.equal(chancePercent(8,10),5.46875);
 assert.equal(chancePercent(16,16),100/65536);
 assert.equal(chancePercent(20,20),100/1048576);
});
test("silence and incomplete windows have no integrated level",()=>{
 const blocks=blockEnergies({sampleRate:44100,numberOfChannels:1,getChannelData:()=>new Float32Array(44100)},0,44100);
 assert.equal(blocks.length,10);
 assert.equal(integratedLufs(blocks),null);
 assert.equal(integratedLufs(Float64Array.of(1,1,1)),null);
 assert.equal(integratedLufs(Float64Array.of(1,1,1,1)),-0.691);
});
