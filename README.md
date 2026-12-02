# Home Assistant Assist Retry

Home Assistant doesn't have a built-in retry functionality for Assist entities, so something like a temporary LLM error results in requests failing. This allows you to create a new conversation agent that wraps another conversational LLM agent (e.g. Gemini, OpenAI, etc) with retry logic, so things retry instead of erroring out. Each retry logs a warning, so you can see how often it happens. There's no latency impact, unless a retry is necessary:

<img width="517" height="404" alt="image" src="https://github.com/user-attachments/assets/c884902b-e15c-4d47-9768-4af685d6976f" />


> [!WARNING]
> This relies on internal parts of Home Assistant's conversation component (how the active
> conversation is shared, and the listener that streams text to the voice pipeline). A Home
> Assistant update could change them. If the agent starts failing after an upgrade, point your
> voice assistant back at the original agent and check the
> [issues](https://github.com/theak/ha-assist-retry/issues). A weekly check in this repo runs
> against the newest Home Assistant release to catch that early.

## Install with HACS

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/theak/ha-assist-retry` with
   type **Integration**.
2. Download **Assist Retry** and restart Home Assistant.
3. **Settings → Devices & services → Add integration → Assist Retry.** Pick the agent to wrap
   and the number of retries (1 is usually enough).
4. **Settings → Voice assistants**, open your assistant and set its conversation agent to the
   new "… (with retry)" agent.

To install by hand instead, copy `custom_components/assist_retry` into your
`config/custom_components/` folder and continue from step 2.

To change the agent or the number of retries later, use **Configure** on the integration.

## Fallback agents

Retrying the same agent doesn't help when its provider is out of quota for a while. Under
**Configure** you can also pick **fallback agents**: when the wrapped agent still fails after its
retries, the request goes to each fallback in order, one attempt each, in the same conversation.

To stop wasting attempts on an agent that keeps failing, set **Switch after** (failed requests in a
row) and **Switch for** (hours, 0 = off). Once the wrapped agent has failed that many requests in a
row, requests start with the fallbacks for that long, and the wrapped agent becomes the last resort.
The agent's attributes show `failures_in_a_row` and `switched_until`, the switch fires an
`assist_retry_switched` event, and the `assist_retry.use_wrapped_agent` action ends a switch early:

```yaml
action: assist_retry.use_wrapped_agent
target:
  entity_id: conversation.gemini_with_retry
```

The `assist_retry_retried` event also says which agent answered (`answered_by`). To test the
fallback, run `assist_retry.simulate_failure` with `count` one higher than your retries.

## Testing it

The `assist_retry.simulate_failure` action makes the next attempts fail without calling the
wrapped agent. Run it with `count: 1`, then ask your voice assistant something: you should get a
normal answer, a "retrying" warning in the log, and an `assist_retry_retried` event.

```yaml
action: assist_retry.simulate_failure
data:
  count: 1
```

## Counting retries

Each request that needed a retry fires an `assist_retry_retried` event when it finishes, with
the wrapper's `entity_id`, the wrapped `agent`, how many `retries` it took, `recovered` (true if a
retry answered it) and `simulated` (true if `simulate_failure` caused it). To see how often
retries happen and how often they help, make two Counter helpers and count the real ones:

```yaml
triggers:
  - trigger: event
    event_type: assist_retry_retried
    event_data:
      simulated: false
actions:
  - action: counter.increment
    target:
      entity_id: counter.assist_retries
  - if: "{{ trigger.event.data.recovered }}"
    then:
      - action: counter.increment
        target:
          entity_id: counter.assist_retry_saves
```

## License

MIT
