#!/usr/bin/env node
// Entry point for the Node edition of DevTerm.
import { main } from "../src-node/cli.js";

process.exitCode = await main(process.argv.slice(2));
