import express from "express";
import { createApp } from "./node_modules/@modelcontextprotocol/server-everything/dist/transports/sse.js";

const token = process.env.NEXUS_E2E_CATALOG_SSE_TOKEN;
if (!token) throw new Error("Set a temporary QA bearer token.");
const server = express();
server.use((request, response, next) => {
  if (request.headers.authorization !== `Bearer ${token}`) {
    response.sendStatus(401);
    return;
  }
  next();
});
server.use(createApp());
server.listen(3001, "0.0.0.0");
