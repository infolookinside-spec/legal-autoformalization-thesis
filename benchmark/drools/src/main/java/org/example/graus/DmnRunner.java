package org.example.graus;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.kie.api.KieServices;
import org.kie.api.builder.KieBuilder;
import org.kie.api.builder.KieFileSystem;
import org.kie.api.builder.Message;
import org.kie.api.builder.ReleaseId;
import org.kie.api.runtime.KieContainer;
import org.kie.api.runtime.KieRuntimeFactory;
import org.kie.dmn.api.core.*;
import java.io.*;
import java.math.BigDecimal;
import java.nio.file.*;
import java.time.*;
import java.util.*;
import javax.xml.XMLConstants;
import javax.xml.parsers.DocumentBuilderFactory;
import org.w3c.dom.*;

/** One invocation per model/input case; never silently recovers from compilation errors. */
public final class DmnRunner {
    private static final ObjectMapper JSON = new ObjectMapper();
    public static void main(String[] args) throws Exception {
        ObjectNode reply = JSON.createObjectNode();
        try {
            if (args.length != 2) throw new IllegalArgumentException("Usage: java -jar runner.jar model.xml inputs.json");
            Path modelPath = Paths.get(args[0]).toAbsolutePath();
            JsonNode request = JSON.readTree(Files.readString(Paths.get(args[1])));
            if (!request.isObject()) throw new IllegalArgumentException("Inputs must be JSON object");
            KieServices ks = KieServices.Factory.get();
            KieFileSystem fs = ks.newKieFileSystem();
            ReleaseId id = ks.newReleaseId("org.example.graus", "model-" + UUID.randomUUID(), "1.0.0");
            fs.generateAndWritePomXML(id);
            fs.write("src/main/resources/decision.dmn", ks.getResources().newByteArrayResource(Files.readAllBytes(modelPath)).setSourcePath("decision.dmn"));
            KieBuilder builder = ks.newKieBuilder(fs).buildAll();
            List<Map<String,Object>> diagnostics = new ArrayList<>();
            for (Message msg : builder.getResults().getMessages()) {
                diagnostics.add(Map.of("severity", msg.getLevel().toString(), "message", msg.getText()));
            }
            reply.putPOJO("compile_messages", diagnostics);
            if (builder.getResults().hasMessages(Message.Level.ERROR)) {
                reply.put("status", "COMPILE_ERROR");
            } else {
                KieContainer container = ks.newKieContainer(id);
                try {
                    DMNRuntime runtime = KieRuntimeFactory.of(container.getKieBase()).get(DMNRuntime.class);
                    List<DMNModel> models = runtime.getModels();
                    if (models.size() != 1) throw new IllegalStateException("Expected one model, loaded " + models.size());
                    DMNModel model = models.get(0);
                    reply.put("model_name", model.getName());
                    reply.put("model_namespace", model.getNamespace());
                    DMNContext context = runtime.newContext();
                    Map<String,String> inputTypes = readInputTypes(modelPath);
                    Iterator<Map.Entry<String,JsonNode>> fields = request.fields();
                    while (fields.hasNext()) {
                        Map.Entry<String,JsonNode> field = fields.next();
                        context.set(field.getKey(), asFeelValue(field.getValue(), inputTypes.get(field.getKey())));
                    }
                    DMNResult result = runtime.evaluateAll(model, context);
                    reply.put("status", result.hasErrors() ? "EVALUATION_ERROR" : "OK");
                    reply.put("has_errors", result.hasErrors());
                    List<Map<String,Object>> messages = new ArrayList<>();
                    for (DMNMessage m : result.getMessages()) {
                        Map<String,Object> d = new LinkedHashMap<>();
                        d.put("severity", m.getSeverity().toString());
                        d.put("message", m.getMessage());
                        d.put("source_id", m.getSourceId());
                        messages.add(d);
                    }
                    reply.putPOJO("evaluation_messages", messages);
                    Map<String,Object> decisions = new LinkedHashMap<>();
                    for (DMNDecisionResult d : result.getDecisionResults()) {
                        Map<String,Object> entry = new LinkedHashMap<>();
                        entry.put("id", d.getDecisionId());
                        entry.put("status", d.getEvaluationStatus().toString());
                        entry.put("value", jsonSafe(d.getResult()));
                        decisions.put(d.getDecisionName(), entry);
                    }
                    reply.putPOJO("decisions", decisions);
                    Map<String,Object> outputs = new LinkedHashMap<>();
                    for (Map.Entry<String,Object> e : result.getContext().getAll().entrySet())
                        outputs.put(e.getKey(), jsonSafe(e.getValue()));
                    reply.putPOJO("full_context", outputs);
                } finally { container.dispose(); }
            }
        } catch (Exception e) {
            reply.put("status", "RUNNER_ERROR");
            reply.put("error_type", e.getClass().getName());
            reply.put("error", String.valueOf(e.getMessage()));
        }
        System.out.println(JSON.writeValueAsString(reply));
    }
    private static Map<String,String> readInputTypes(Path modelPath) throws Exception {
        DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
        factory.setNamespaceAware(true);
        factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
        factory.setFeature("http://xml.org/sax/features/external-general-entities", false);
        factory.setFeature("http://xml.org/sax/features/external-parameter-entities", false);
        factory.setFeature(XMLConstants.FEATURE_SECURE_PROCESSING, true);
        factory.setExpandEntityReferences(false);
        Document doc = factory.newDocumentBuilder().parse(modelPath.toFile());
        NodeList inputs = doc.getElementsByTagNameNS("*", "inputData");
        Map<String,String> result = new LinkedHashMap<>();
        for (int i = 0; i < inputs.getLength(); i++) {
            Element input = (Element) inputs.item(i);
            NodeList variable = input.getElementsByTagNameNS("*", "variable");
            String name = input.getAttribute("name");
            String typ = "";
            if (variable.getLength() > 0) {
                Element v = (Element) variable.item(0);
                if (!v.getAttribute("name").isEmpty()) name = v.getAttribute("name");
                typ = v.getAttribute("typeRef");
            }
            if (!name.isEmpty()) result.put(name,typ);
        }
        return result;
    }
    private static Object asFeelValue(JsonNode node, String typeRef) {
        if (node.isTextual() && typeRef != null && typeRef.replaceFirst("^.*:", "").equals("date"))
            return LocalDate.parse(node.textValue());
        if (node.isNull()) return null;
        if (node.isBoolean()) return node.booleanValue();
        if (node.isNumber()) return node.decimalValue();
        if (node.isTextual()) return node.textValue();
        if (node.isArray()) { List<Object> values = new ArrayList<>(); for (JsonNode child : node) values.add(asFeelValue(child, null)); return values; }
        if (node.isObject()) { Map<String,Object> values = new LinkedHashMap<>(); node.fields().forEachRemaining(e -> values.put(e.getKey(), asFeelValue(e.getValue(), null))); return values; }
        throw new IllegalArgumentException("Unsupported input JSON node " + node.getNodeType());
    }
    private static Object jsonSafe(Object value) {
        if (value == null || value instanceof String || value instanceof Boolean) return value;
        if (value instanceof Number) return value;
        if (value instanceof LocalDate || value instanceof LocalDateTime || value instanceof LocalTime || value instanceof ZonedDateTime || value instanceof OffsetDateTime || value instanceof Duration || value instanceof Period) return value.toString();
        if (value instanceof Map<?,?> m) { Map<String,Object> ret=new LinkedHashMap<>(); for (Map.Entry<?,?> e:m.entrySet()) ret.put(String.valueOf(e.getKey()),jsonSafe(e.getValue())); return ret; }
        if (value instanceof Collection<?> c) { List<Object> ret=new ArrayList<>(); for(Object o:c)ret.add(jsonSafe(o)); return ret; }
        return String.valueOf(value);
    }
}
