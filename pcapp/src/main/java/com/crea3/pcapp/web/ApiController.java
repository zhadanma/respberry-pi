package com.crea3.pcapp.web;

import com.crea3.pcapp.dto.Ack;
import com.crea3.pcapp.dto.AlertRequest;
import com.crea3.pcapp.dto.ConfigDto;
import com.crea3.pcapp.dto.ReportRequest;
import com.crea3.pcapp.entity.AlertEntity;
import com.crea3.pcapp.entity.ReportEntity;
import com.crea3.pcapp.service.AlertService;
import com.crea3.pcapp.service.ClipService;
import com.crea3.pcapp.service.ConfigService;
import com.crea3.pcapp.service.ReportService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/** 监控端调用的接口，全部位于 /api/**，由 ApiTokenFilter 鉴权。 */
@RestController
@RequestMapping("/api")
public class ApiController {

    private static final Logger log = LoggerFactory.getLogger(ApiController.class);

    private final ReportService reportService;
    private final AlertService alertService;
    private final ConfigService configService;
    private final ClipService clipService;

    public ApiController(ReportService reportService, AlertService alertService,
                         ConfigService configService, ClipService clipService) {
        this.reportService = reportService;
        this.alertService = alertService;
        this.configService = configService;
        this.clipService = clipService;
    }

    @PostMapping("/report")
    public Ack report(@RequestBody ReportRequest request) {
        ReportEntity saved = reportService.save(request);
        return Ack.ok(saved.getId());
    }

    @PostMapping("/alert")
    public Ack alert(@RequestBody AlertRequest request) {
        AlertEntity saved = alertService.save(request);
        try {
            clipService.onAlert(saved);
        } catch (RuntimeException exception) {
            // 片段录制失败不能影响警报落库与返回
            log.warn("启动事件片段录制失败：alert={}", saved.getId(), exception);
        }
        return Ack.ok(saved.getId());
    }

    @GetMapping("/config")
    public ConfigDto config() {
        return ConfigDto.from(configService.get());
    }
}
