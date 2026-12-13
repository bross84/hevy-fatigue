"""Check opt-in, timer controls, reload and mounted delivery on the disposable preview."""
import time

from playwright.sync_api import expect, sync_playwright

URL = "http://127.0.0.1:8135"
COUNT = URL + "/_preview/rest-alert-count"

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(channel="msedge", headless=True)
    context = browser.new_context(viewport={"width": 390, "height": 844})
    marker = context.request.get(COUNT)
    assert marker.ok and marker.json() == {"recorded": 0}, "Requires a fresh recording preview"
    context.route("https://**/*", lambda route: route.abort())
    # Replace the platform subscription API before page scripts run. No push service is contacted.
    context.add_init_script("""
      Object.defineProperty(window, "Notification", {value: {
        get permission() { return sessionStorage.allowed || "default"; },
        async requestPermission() { sessionStorage.allowed = "granted"; return "granted"; }
      }});
      const fake = {
        endpoint: "https://web.push.apple.com/rest-alert-browser-fixture",
        toJSON() { return {endpoint: this.endpoint, keys: {auth: "fake", p256dh: "fake"}}; },
        async unsubscribe() { return true; }
      };
      Object.defineProperty(PushManager.prototype, "subscribe", {value: async () => fake});
      Object.defineProperty(PushManager.prototype, "getSubscription", {value: async () => null});
    """)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("""
        window.notes = [];
        const start = OscillatorNode.prototype.start;
        OscillatorNode.prototype.start = function(...args) {
            window.notes.push(this.frequency.value);
            return start.apply(this, args);
        };
    """)
    page.goto(URL + "/training/log")
    page.get_by_role("button", name="Start an empty workout", exact=True).click()
    pill = page.locator("#restPill")
    pill.click()
    row = page.locator("button.rest-alert")
    expect(row).to_have_count(1)
    expect(row).to_have_text("Rest alert · Off")
    row.click()
    dialog = page.locator("#beepDialog")
    expect(dialog).to_be_visible()
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    mode = dialog.get_by_label("Alert mode")
    save = dialog.get_by_role("button", name="Save", exact=True)
    expect(mode).to_have_value("off")
    mode.select_option("auto")
    dialog.get_by_role("button", name="Test three beeps").click()
    page.wait_for_function("notes.length === 3", timeout=5000)
    assert page.evaluate("Notification.permission") == "default"
    dialog.get_by_label("Tone").select_option("low")
    save.click()
    expect(row).to_have_text("Rest alert · Automatic")
    row.click()
    expect(mode).to_have_value("auto")
    route = URL + "/training/api/push/rest-alert"
    test = page.get_by_role("button", name="Send test alert")
    test.click()
    expect(test.locator("small")).to_have_text("Preview only. No notification was sent.")
    dialog.get_by_role("button", name="Cancel").click()
    assert context.request.get(COUNT).json() == {"recorded": 0}

    def response(method):
        return page.expect_response(lambda r: r.url == route and r.request.method == method)

    with response("PUT") as scheduled:
        page.get_by_role("button", name="Start 3:00", exact=True).click()
    assert scheduled.value.status == 204
    page.wait_for_function("Date.now() >= ghostUntil")
    pill.click()
    with response("PUT") as nudged:
        page.get_by_role("button", name="+15", exact=True).click()
    assert 193 <= nudged.value.request.post_data_json["remaining_seconds"] <= 195
    with response("PUT") as restored:
        page.reload()
    assert restored.value.status == 204
    pill.click()
    # The running-rest sheet offers the alerts row; turning alerts back on mid-rest schedules this rest.
    expect(row).to_have_text("Rest alert · Automatic")
    row.click()
    mode.select_option("beeps")
    save.click()
    expect(row).to_have_text("Rest alert · Timer beeps")
    row.click()
    mode.select_option("auto")
    with response("PUT") as rescheduled:
        save.click()
    assert rescheduled.value.status == 204
    expect(row).to_have_text("Rest alert · Automatic")
    with response("DELETE") as cancelled:
        page.get_by_role("button", name="Skip", exact=True).click()
    assert cancelled.value.status == 204
    assert page.evaluate("restEnd === null")
    with page.expect_response(lambda r: r.url.endswith("/api/push/claim")) as claim:
        page.evaluate("restStart(1, null)")
    assert claim.value.json() == {"claimed": True}
    page.wait_for_function("notes.length === 3", timeout=5000)
    assert page.evaluate("notes") == [550, 550, 550]
    page.wait_for_timeout(3200)
    assert context.request.get(COUNT).json() == {"recorded": 0}
    with response("PUT"):
        page.evaluate("restStart(1, null)")
    page.evaluate("""() => {
        Object.defineProperty(document, 'hidden', {configurable: true, value: true});
        document.dispatchEvent(new Event('visibilitychange'));
    }""")
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        recorded = context.request.get(COUNT).json()["recorded"]
        if recorded:
            break
        time.sleep(.1)
    assert recorded == 1, f"Expected a single recorded delivery, got {recorded}"
    page.evaluate("delete document.hidden; document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_function("restDone")
    assert page.evaluate("notes") == [550, 550, 550]
    pill.click()
    pill.click()
    row.click()
    mode.select_option("off")
    save.click()
    expect(row).to_have_text("Rest alert · Off")
    # Only the explicit combined option may produce both cues.
    for choice, beeps, deliveries in [
        ("off", 0, 1), ("beeps", 3, 1), ("push", 0, 2), ("both", 3, 3)
    ]:
        row.click()
        mode.select_option(choice)
        save.click()
        expect(dialog).not_to_be_visible()
        page.get_by_role("button", name="Close", exact=True).last.click()
        page.evaluate("notes.length = 0; restStart(1, null)")
        page.wait_for_function("restDone")
        page.wait_for_timeout(1650)
        assert page.evaluate("notes.length") == beeps, choice
        assert context.request.get(COUNT).json()["recorded"] == deliveries, choice
        pill.click()
        pill.click()
    row.click()
    mode.select_option("off")
    save.click()
    expect(row).to_have_text("Rest alert · Off")
    assert not errors, errors
    browser.close()
    print("Mounted recording preview passed opt-in, start, nudge, reload, skip, delivery and opt-out.")
