# OSIRIS — Main Product Handoff

**Repository:** https://github.com/maxs-floger1749/OSIRIS  
**Default branch:** not re-verified in this document  
**Evidence basis:** repository README fetched on 2026-12-20. The repository source was not broadly inspected.

## Product identity

The README expands OSIRIS as **Open Source Intelligence & Reconnaissance Integrated System**. It describes a real-time global intelligence dashboard combining public and external data sources in a map-based interface.

The README's stated stack:
- Next.js 16
- TypeScript 5
- MapLibre GL / WebGL rendering

The README positions the product as a situational-awareness and OSINT interface, with progressive, viewport-aware data loading and multiple map layers.

## README-documented capability areas

- Aviation: commercial, private, military aircraft; OpenSky Network.
- Maritime: ports and chokepoints; documented as static naval intelligence.
- CCTV: public traffic-camera inventories and previews from multiple transport agencies and public webcam sources.
- Seismic: USGS earthquake data.
- Fires: NASA FIRMS.
- News: global broadcaster streams and news feeds.
- Weather and natural events: NASA EONET and related sources.
- Space: NOAA space-weather data and satellite information.
- Cyber: CVE threat data and vulnerability scanning.
- Conflict context: curated conflict/tension zones and linked news headlines.
- Crypto and sanctions: BTC/ETH lookups and sanctions-list matching.
- Telegram OSINT: public-channel web previews, geoparsing, and links to original posts.

Other README-documented components:
- OI Assist and OI Forecast experiences, with bring-your-own-model-key support.
- RECON toolkit: port scanning, DNS, WHOIS, SSL/TLS, IP intelligence, CVE lookup, crypto wallet lookup, sanctions search.
- REST API under `/api/oi`, Server-Sent Events, and MCP endpoint under `/api/mcp`.
- Docker/self-hosting instructions and a live demo link.

Treat these as documentation claims, not independently verified current runtime behavior. APIs, providers, quotas, feed availability, and model support may change.

## High-level architecture in README

The documented architecture is:

1. Browser client: MapLibre GL, HUD/panels, map layers, controls, RECON toolkit.
2. Next.js API routes: endpoints for flights, earthquakes, CCTV, news, fires, maritime, GDELT, satellites, weather, scanners, Sentinel, Telegram, and OSINT subdomains.
3. External data sources: public data APIs, transport camera sources, news/RSS feeds, blockchain explorers, sanctions datasets, and public Telegram previews.

The README says map rendering is GPU/WebGL-based and data loading is progressive and viewport-aware. Verify implementation before relying on performance claims.

## Local start (as documented)

```bash
git clone https://github.com/simplifaisoul/osiris.git
cd osiris
npm install
npm run dev
```

Open `http://localhost:3000`.

The README also documents Docker Compose self-hosting and a prebuilt GHCR image. Before using these commands, verify the current repository's own Docker documentation and deployment configuration. Do not assume the upstream clone URL is the same as the user's repository.

## Safety and scope

The main OSIRIS repository has a strict protected path:

**`.osiris_data` is forbidden.**

Never read, enumerate, fetch, copy, download, export, stage, upload, modify, or delete this path or any content beneath it. Do not use repository archive downloads, recursive tree operations, or broad checkout/export commands that might include it.

For automated work:
- use exact-file reads only;
- require a positive per-task allowlist;
- reject protected paths before any network or filesystem access;
- keep tests and modifications limited to approved source files;
- do not expose personal or private data in AI prompts, logs, PRs, or artifacts.

## What remains unknown

This handoff did not inspect the OSIRIS source tree or run its tests. The following must be established from safe, explicitly allowed files:
- current package scripts and dependency versions;
- exact API route implementations and current external providers;
- current tests and CI status;
- runtime environment variables and deployment details;
- actual relationship to OSIRIS-CORE;
- exact files approved for AI modification.

Do not infer these from the README alone.
