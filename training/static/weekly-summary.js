/* Hides the weekly-summary-v1 block from the AI Coach chat bubble. The block is read by the
   Dashboard's Week in review card (verdict, take, watch, reasons), never rendered here as raw JSON,
   and never written anywhere by this file. */
const WeeklySummary = (() => {
  const FENCE = 'weekly-summary-v1';
  const COMPLETE = new RegExp('```' + FENCE + '[ \\t]*\\r?\\n[\\s\\S]*?```', 'g');
  const OPEN = new RegExp('```' + FENCE + '[\\s\\S]*$');

  // Remove the machine-readable block from the text people read; found is true when one exists.
  function strip(text) {
    const value = String(text || '');
    const result = value.replace(COMPLETE, '').replace(OPEN, '');
    return {text: result, found: result !== value};
  }

  return {strip};
})();
