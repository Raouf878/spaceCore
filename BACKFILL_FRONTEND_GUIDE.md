# Satellite Data Backfill - Frontend Integration Guide

When a farm is created with a season date range, we backfill all historical satellite indices (NDVI, EVI, SAVI, etc.) from `season_start` to today. This doc covers the API endpoints and UI flow you need to implement.

---

## API Endpoints

### 1. Trigger Backfill

```
POST /farms/{farm_id}/backfill
```

**Body (all fields optional):**
```json
{
  "season_start": "2025-10-01",
  "season_end": "2026-04-04",
  "interval_days": 5
}
```

- If `season_start`/`season_end` are omitted, the backend reads them from the farm record in the database.
- `interval_days` defaults to 5 (matches Sentinel-2 revisit cycle).

**Response:**
```json
{
  "job_id": "a1b2c3d4-...",
  "farm_id": "f5e6d7c8-...",
  "dates_queued": 37,
  "interval_days": 5,
  "season_start": "2025-10-01",
  "season_end": "2026-04-04",
  "message": "Queued 37 dates for backfill processing"
}
```

Save `job_id` — you'll need it to track progress.

---

### 2. Track Progress

```
GET /process/status/{job_id}
```

**Response:**
```json
{
  "job_id": "a1b2c3d4-...",
  "job_name": "backfill_f5e6d7c8_2025-10-01_2026-04-04",
  "status": "running",
  "progress": "12/37",
  "percent": 32.43,
  "farms_processed": 12,
  "farms_failed": 0,
  "started_at": "2026-04-04T10:30:00",
  "completed_at": null
}
```

**Key fields:**
| Field | Use |
|---|---|
| `status` | `"running"` or `"completed"` — controls when to stop polling |
| `percent` | 0-100, drives the progress bar |
| `progress` | Human-readable `"12/37"` for display |
| `farms_processed` | Successful date scans |
| `farms_failed` | Failed date scans (no satellite image found, cloud cover too high, etc.) |
| `completed_at` | Non-null when finished |

---

## Frontend Flow

### Step 1: Call Backfill After Farm Creation

After the user creates a farm (or when they click a "Load Satellite Data" button):

```js
const response = await fetch(`${API_URL}/farms/${farmId}/backfill`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    // optional overrides, omit to use DB values
    // season_start: '2025-10-01',
    // season_end: '2026-04-04',
  })
});

const { job_id, dates_queued } = await response.json();
```

### Step 2: Poll for Progress

```js
const pollInterval = setInterval(async () => {
  const res = await fetch(`${API_URL}/process/status/${jobId}`);
  const job = await res.json();

  // Update UI
  setProgress(job.percent);
  setStatusText(`Loading satellite data... ${job.progress}`);

  // Stop when done
  if (job.status === 'completed') {
    clearInterval(pollInterval);
    setStatusText(`Done! ${job.farms_processed} scans loaded, ${job.farms_failed} failed.`);
    // Now fetch and display the indices
  }
}, 5000); // Poll every 5 seconds
```

### Step 3: Show Results

Once backfill is complete, the farm's indices are available at:

```
GET /farms/{farm_id}/indices              → all index records (paginated)
GET /farms/{farm_id}/indices/latest       → most recent indices
GET /farms/{farm_id}/indices/timeseries?start_date=2025-10-01&end_date=2026-04-04
                                          → time series for charts
```

---

## UI States

```
┌─────────────────────────────────────────────┐
│  IDLE (no backfill running)                 │
│  [Load Satellite Data] button               │
└──────────────┬──────────────────────────────┘
               │ user clicks
               v
┌─────────────────────────────────────────────┐
│  LOADING                                    │
│  "Loading satellite data... 12/37 (32%)"    │
│  ████████░░░░░░░░░░░░░░░░  32%             │
│                                             │
│  Start polling GET /process/status/{job_id} │
└──────────────┬──────────────────────────────┘
               │ status === "completed"
               v
┌─────────────────────────────────────────────┐
│  DONE                                       │
│  "Satellite data loaded! 37 scans complete" │
│  Show indices charts / heatmaps             │
└─────────────────────────────────────────────┘
```

---

## Error Handling

| HTTP Status | Meaning | UI Action |
|---|---|---|
| 400 | Missing season_start, bad dates, no bbox | Show error message to user |
| 404 | Farm not found | Redirect or show error |
| 500 | Server error | Show retry option |

If `farms_failed > 0` after completion, some dates had no satellite coverage (cloudy days, no image available). This is normal — show it as info, not error.

---

## Notes

- Each backfill date fetches a Sentinel-2 satellite image and computes 12+ vegetation indices. This takes a few seconds per date.
- A 6-month season with 5-day intervals = ~37 dates = roughly 2-5 minutes total.
- Re-running backfill on the same farm is safe — it overwrites existing data (upsert).
- The farm must have `season_start` set either during creation or in the database before calling backfill.
