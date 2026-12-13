# Licensing

Date: 2026-10-25
Updated: 2026-12-13 — MIT replaces PolyForm Strict; WPSync will not sell
commercial licenses.

## Decision

WPSync is released under the MIT License, with the notice
`Copyright (c) 2026 Emrah Diril`. Package metadata and the website's
`composer.json` use the SPDX expression `MIT`. There are no paid licenses,
commercial terms, or pricing, and the website and `llms.txt` carry no pricing
section.

## Rationale

WPSync is not being developed as a business. PolyForm Strict 1.0.0 was chosen
for free personal use, paid business use, and source that could be read but
not forked or redistributed, and a plan for selling yearly business licenses
followed. That plan was never implemented and is dropped. Without a paid
offering, Strict's restrictions only stop people from using, changing, and
sharing the tool. MIT is the common permissive license for small developer
tools and asks only that the copyright and permission notice travel with
copies.

## Boundaries

Releases already published keep the license they were distributed with; MIT
applies from the next release.

Runtime dependencies must use permissive licenses (such as MIT, BSD, or
Apache) so WPSync can stay MIT-licensed. Copyleft code such as WordPress's GPL
source cannot be incorporated; WPSync reimplements any WordPress behavior it
needs and checks it against WordPress's output.
