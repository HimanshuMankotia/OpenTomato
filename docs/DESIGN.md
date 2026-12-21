# Dispatch decisions

| Public evidence | Decision for OpenTomato |
| --- | --- |
| [Uber Engineering](https://www.uber.com/in/en/blog/fulfillment-platform-rearchitecture/) describes concurrent changes to trips and drivers, coordinated writes and asynchronous follow-up. | Lock orders, reserve physical slots and record a unique assignment in the same transaction. |
| [Zomato's Pulse team](https://www.eternal.com/blog/pulse/) discusses unreliable mobile links and live delivery tracking. | Send a complete authorized snapshot and timeline on every SSE connection. Withdraw ETA on stale GPS. |
| [Swiggy's logistics team](https://medium.com/swiggy-bytes/logistic-zones-for-assignment-48d9ce06c4a8) describes partitioning assignment work and geographic trade-offs. | Measure demand and available capacity around each kitchen. Expand the radius under pressure while retaining distance order. |
| [Rapido Labs](https://medium.com/rapido-labs/improving-dispatch-with-data-6a307dab7ecc) documents the gap between radial proximity and travel time. | Honor the nearest-rider requirement. Estimate time separately from observed speed, and avoid claims of traffic awareness. |
| [Amazon Science](https://www.amazon.science/latest-news/the-science-behind-grouping-amazon-package-deliveries) describes grouping nearby deliveries under capacity constraints. | Compare both drop sequences for two orders sharing a pickup and cap the detour. |
| [Flipkart's chief data scientist](https://stories.flipkart.com/ai-qna-mayur-datar) discusses turning ambiguous addresses into locations. | Require confirmation of map pins or device coordinates in the UI. An approximate city view never becomes the delivery address. |

These are design adaptations. The companies' internal implementations and results do not establish OpenTomato's performance.
