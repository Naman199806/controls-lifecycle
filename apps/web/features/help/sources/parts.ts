/** Brief 288: help for parts, spares, sourcing and the installed base. */
import { page, task, type HelpPage } from "../types";

export const PARTS_PAGES: HelpPage[] = [
  page("/select", "Find a part", "Find a part and check what fits, with the source for every answer.", [
    task("Look up a part", "Type the catalog number or what the part does.", "Read the answer and its cited source.", "Open a part to see where it is used and in stock."),
    task("Check what fits", "Open the part.", "Read the verdict and its source.", "Ask a person if the source is missing."),
    task("Find a replacement", "Search the old part.", "Read the listed alternatives.", "Check each one's source."),
  ]),
  page("/spares", "Spares", "What is on the shelf and which parts are at risk.", [
    task("See what is at risk", "Look at the at-risk list first.", "Open a part to see stock and where it is used.", "Start a quote for what is short."),
    task("Check stock", "Search the part.", "Read the count and the shelf.", "Update it if it is wrong."),
    task("Import the storeroom", "Open Import.", "Pick your file.", "Check the preview, then confirm."),
  ]),
  page("/installed-base", "Installed base", "Every installed device and where it is in its lifecycle.", [
    task("Find ending parts", "Filter by lifecycle status.", "Open a device to see where it is used.", "Plan a replacement for end-of-life ones."),
    task("Find a device", "Search by catalog number.", "Open it.", "Read the machines that use it."),
    task("Export the list", "Filter to what you need.", "Choose Export.", "Open the file."),
  ]),
  page("/devices", "Device", "One installed device and where it is used.", [
    task("See where it is used", "Read the machines list.", "Open one.", "Check its spare."),
    task("Check lifecycle", "Read the status and its source.", "Open the source.", "Plan a replacement if it is ending."),
    task("Find a spare", "Open spares for the device.", "Read stock.", "Start a quote if short."),
  ]),
  page("/sourcing", "Sourcing", "Quotes and suppliers for the parts you need to buy.", [
    task("Ask for a quote", "Pick the part to buy.", "Compare quotes and lead times.", "Send the request from your own mail."),
    task("Add a supplier", "Open Suppliers.", "Choose Add.", "Save the contact."),
    task("Compare quotes", "Open the request.", "Read lead times side by side.", "Mark the one you chose."),
  ]),
  page("/cad", "CAD", "Brackets and fixtures made from a few inputs.", [
    task("Make a part", "Choose New.", "Enter the sizes.", "Check the preview and save."),
    task("Open one you made", "Open the list.", "Pick it.", "Download the file."),
    task("Change a size", "Open the part.", "Change the input.", "Save as new."),
  ]),
];
