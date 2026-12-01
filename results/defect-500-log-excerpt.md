# 建单 500 的后端日志摘录

来源：2026-12-01 12:00 那一轮 200 并发压测期间，被测后端控制台输出。
（当时的 `backend-pool30.log` 随后被重启覆盖，这里保留原始几行；完整失败计数见
`results/20261201-115224-after/u200_failures.csv`，记了 179 次 `POST /api/tickets` 500。）

```
2026-12-01 12:02:33.164 ERROR [547fede331574d6ca3660bbd2ce3a46d] c.w.common.GlobalExceptionHandler - unexpected error traceId=547fede331574d6ca3660bbd2ce3a46d
org.springframework.dao.DuplicateKeyException:
### Error updating database.  Cause: java.sql.SQLIntegrityConstraintViolationException: Duplicate entry 'WO-20261201-0266' for key 'ticket.uk_ticket_no'
### The error may exist in com/workorder/ticket/TicketMapper.java (best guess)
### The error may involve com.workorder.ticket.TicketMapper.update-Inline
### The error occurred while setting parameters
### SQL: UPDATE ticket  SET ticket_no=?       WHERE  (id = ?)
### Cause: java.sql.SQLIntegrityConstraintViolationException: Duplicate entry 'WO-20261201-0266' for key 'ticket.uk_ticket_no'
	at org.springframework.jdbc.support.SQLErrorCodeSQLExceptionTranslator.doTranslate(SQLErrorCodeSQLExceptionTranslator.java:254)
	at org.mybatis.spring.MyBatisExceptionTranslator.translateExceptionIfPossible(MyBatisExceptionTranslator.java:95)
	at com.baomidou.mybatisplus.core.override.MybatisMapperMethod.execute(MybatisMapperMethod.java:71)
	...
Caused by: java.sql.SQLIntegrityConstraintViolationException: Duplicate entry 'WO-20261201-0266' for key 'ticket.uk_ticket_no'
	at com.mysql.cj.jdbc.exceptions.SQLError.createSQLException(SQLError.java:109)
	...
```

对应的代码（修复前）：

```java
String ticketNo = "WO-" + now.format(TICKET_NO_DATE) + "-" + String.format("%04d", ticket.getId() % 10000);
```

同一天第 10001 单起，`id % 10000` 回绕，与当天早先的单号撞 `uk_ticket_no`。
修复后改为用完整自增 id，回归用例 `TicketServiceTest#submitKeepsTicketNoUniqueBeyondTenThousand`。
