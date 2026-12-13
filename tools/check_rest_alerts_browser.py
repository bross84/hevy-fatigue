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
    page.get_by_role("button", name="Rest beeps · Off").click()
    dialog = page.locator("#beepDialog")
    expect(dialog).to_be_visible()
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    dialog.get_by_role("button", name="Test three beeps").click()
    page.wait_for_function("notes.length === 3", timeout=5000)
    assert not dialog.get_by_label("Enable rest beeps").is_checked()
    dialog.get_by_label("Enable rest beeps").check()
    dialog.get_by_label("Tone").select_option("low")
    dialog.get_by_role("button", name="Save").click()
    expect(page.get_by_role("button", name="Rest beeps · On")).to_be_visible()
    row = page.get_by_role("button", name="Turn on rest alerts", exact=False)
    expect(row.locator("small")).to_have_text("Chime on your lock screen when rest ends.")
    row.click()
    expect(page.get_by_role("button", name="Rest alerts on ✓", exact=False)).to_be_visible()
    route = URL + "/training/api/push/rest-alert"
    test = page.get_by_role("button", name="Send test alert")
    test.click()
    expect(test.locator("small")).to_have_text("Preview only. No notification was sent.")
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
    on_row = page.get_by_role("button", name="Rest alerts on ✓", exact=False)
    expect(on_row).to_be_visible()
    on_row.click()
    off_row = page.get_by_role("button", name="Turn on rest alerts", exact=False)
    expect(off_row).to_be_visible()
    with response("PUT") as rescheduled:
        off_row.click()
    assert rescheduled.value.status == 204
    expect(on_row).to_be_visible()
    with response("DELETE") as cancelled:
        page.get_by_role("button", name="Skip", exact=True).click()
    assert cancelled.value.status == 204
    assert page.evaluate("restEnd === null")
    with response("PUT"):
        page.evaluate("restStart(1, null)")
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        recorded = context.request.get(COUNT).json()["recorded"]
        if recorded:
            break
        time.sleep(.1)
    assert recorded == 1, f"Expected a single recorded delivery, got {recorded}"
    page.wait_for_function("restDone")
    assert page.evaluate("notes") == [550, 550, 550]
    pill.click()
    pill.click()
    page.get_by_role("button", name="Rest alerts on ✓", exact=False).click()
    expect(page.get_by_role("button", name="Turn on rest alerts", exact=False)).to_be_visible()
    assert not errors, errors
    browser.close()
    print("Mounted recording preview passed opt-in, start, nudge, reload, skip, delivery and opt-out.")
