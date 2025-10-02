# API Documentation

This document provides a detailed description of the available API endpoints for the log monitoring service. The service offers both a RESTful API for traditional HTTP requests and a WebSocket API for real-time communication.

---

## 1. RESTful API

The RESTful API provides a simple way to fetch log data via standard HTTP GET requests.

### GET /logs

This endpoint retrieves a paginated and filterable list of logs.

**URL:** `/logs`

**Method:** `GET`

#### Query Parameters

All parameters are **optional**. You can combine them to create more specific queries.

| Parameter     | Type      | Description                                                                          |
|---------------|-----------|--------------------------------------------------------------------------------------|
| `page`        | `integer` | The page number to retrieve. Defaults to `1`.                                        |
| `log_level`   | `string`  | Filters logs by their level (e.g., `INFO`, `ERROR`, `DEBUG`). Case-insensitive.        |
| `search_term` | `string`  | A search term to find within the log's body. The search is case-insensitive.         |
| `date`        | `string`  | Filters logs by a specific date. The expected format is `YYYY-MM-DD`.                |

#### Example Request

To get the second page of all logs with the level `ERROR` that occurred on October 1, 2025:

```
GET /logs?page=2&log_level=ERROR&date=2025-10-01
```

#### Example Success Response (200 OK)

```json
{
  "logs": [
    {
      "Level": "ERROR",
      "Timestamp": "2025-10-01T14:22:15.123+0300",
      "body": {
        "message": "Failed to connect to the primary database."
      }
    }
  ],
  "page": 2,
  "total_pages": 5
}
```

---

## 2. WebSocket API

The WebSocket API is designed for real-time, bidirectional communication between the client and the server. It is ideal for applications that need to display live log updates.

### Connection

To initiate a connection, a client should connect to the server's WebSocket URL.

### Events Emitted by the Server

These are events that the server sends to the client.

#### `pagination_info`

- **Description:** Sent immediately after a client connects. It provides initial information about the total number of logs and pages.
- **Payload:**
  ```json
  {
    "total_pages": 150,
    "total_logs": 22450
  }
  ```

#### `log_page`

- **Description:** Contains a page of log data. This event is sent in response to `connect`, `request_page`, and `search_logs` events from the client.
- **Payload:** The same structure as the REST API response.
  ```json
  {
    "logs": [...],
    "page": 1,
    "total_pages": 150
  }
  ```

#### `server_error`

- **Description:** Sent if an error occurs on the server during an operation.
- **Payload:**
  ```json
  {
    "message": "An internal server error occurred."
  }
  ```

### Events Sent by the Client

These are events that the client can send to the server to request data.

#### `request_page`

- **Description:** Requests a specific page of logs without any filters.
- **Payload:**
  ```json
  {
    "page": 3
  }
  ```

#### `search_logs`

- **Description:** The primary way to get filtered and paginated logs. All keys in the payload are **optional**.
- **Payload:**
  ```json
  {
    "page": 1,
    "log_level": "INFO",
    "search_term": "successfully created",
    "date": "2025-09-09"
  }
  ```

