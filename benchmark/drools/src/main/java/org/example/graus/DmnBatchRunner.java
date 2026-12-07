package org.example.graus;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.kie.api.KieServices;
import org.kie.api.builder.*;
import org.kie.api.runtime.*;
import org.kie.dmn.api.core.*;

import javax.xml.XMLConstants;
import javax.xml.parsers.DocumentBuilderFactory;
import org.w3c.dom.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.*;
import java.util.*;

/** Batch reference evaluator: one DMN compilation per JVM, fresh context per case.
 *  Usage: java -cp target/graus-dmn-reference-1.0.0.jar org.example.graus.DmnBatchRunner model.xml requests.jsonl replies.jsonl
 *  requests.jsonl: {"case_id":"...", "inputs":{...}}
 *  replies.jsonl: {"case_id":"...", "reference":{"status":"OK",...}}
 */
public final class DmnBatchRunner {
    private static final ObjectMapper JSON = new ObjectMapper();

    public static void main(String[] args) throws Exception {
        if (args.length != 3) {
            System.err.println("Usage: DmnBatchRunner model.xml requests.jsonl replies.jsonl");
            System.exit(2);
        }
        Path modelPath = Paths.get(args[0]).toAbsolutePath();
        Path requestPath = Paths.get(args[1]);
        Path replyPath = Paths.get(args[2]);
        Map<String, String> types = readInputTypes(modelPath);
        KieServices ks = KieServices.Factory.get();
        KieFileSystem fs = ks.newKieFileSystem();
        ReleaseId id = ks.newReleaseId("org.example.graus", "batch-"+UUID.randomUUID(), "1.0.0");
        fs.generateAndWritePomXML(id);
        fs.write("src/main/resources/decision.dmn", ks.getResources().newByteArrayResource(Files.readAllBytes(modelPath)).setSourcePath("decision.dmn"));
        KieBuilder builder = ks.newKieBuilder(fs).buildAll();
        List<Map<String,Object>> diagnostics = new ArrayList<>();
        for (Message msg : builder.getResults().getMessages()) {
            Map<String,Object> d = new LinkedHashMap<>();
            d.put("severity", msg.getLevel().toString()); d.put("message", msg.getText());diagnostics.add(d);
        }
        boolean compileFailed = builder.getResults().hasMessages(Message.Level.ERROR);
        KieContainer container = null;
        try {
            DMNRuntime runtime = null;
            DMNModel model = null;
            if (!compileFailed) {
                container = ks.newKieContainer(id);
                runtime = KieRuntimeFactory.of(container.getKieBase()).get(DMNRuntime.class);
                List<DMNModel> models = runtime.getModels();
                if (models.size() != 1) throw new IllegalStateException("Expected exactly one model; got "+models.size());
                model = models.get(0);
            }
            try (BufferedReader reader = Files.newBufferedReader(requestPath, StandardCharsets.UTF_8);
                 BufferedWriter writer = Files.newBufferedWriter(replyPath, StandardCharsets.UTF_8)) {
                String line;
                long count=0;
                while ((line=reader.readLine())!=null) {
                    if (line.isBlank()) continue;
                    Map<String,Object> response;
                    String caseId = null;
                    try {
                        JsonNode req = JSON.readTree(line);
                        caseId = req.path("case_id").asText(null);
                        if (caseId==null) throw new IllegalArgumentException("Missing case_id");
                        JsonNode inputs=req.get("inputs");
                        if (inputs==null || !inputs.isObject()) throw new IllegalArgumentException("Missing object inputs");
                        if (compileFailed) {
                            response=new LinkedHashMap<>();
                            response.put("status","COMPILE_ERROR");
                            response.put("compile_messages",diagnostics);
                        } else response=evaluate(runtime,model,types,inputs,diagnostics);
                    } catch (Exception e) {
                        response=new LinkedHashMap<>();
                        response.put("status","RUNNER_ERROR");
                        response.put("error_type",e.getClass().getName());
                        response.put("error",String.valueOf(e.getMessage()));
                    }
                    Map<String,Object> out=new LinkedHashMap<>();
                    out.put("case_id",caseId);
                    out.put("reference",response);
                    writer.write(JSON.writeValueAsString(out));writer.newLine();
                    count++;
                    if (count%1000==0) writer.flush();
                }
            }
        } finally {if(container!=null) container.dispose();}
    }

    private static Map<String,Object> evaluate(DMNRuntime runtime,DMNModel model,Map<String,String> types,JsonNode inputs,List<Map<String,Object>> compileMessages) {
        DMNContext context=runtime.newContext();
        Iterator<Map.Entry<String,JsonNode>> it=inputs.fields();
        while(it.hasNext()) {
            Map.Entry<String,JsonNode> e=it.next();
            context.set(e.getKey(),asFeelValue(e.getValue(),types.get(e.getKey())));
        }
        DMNResult result=runtime.evaluateAll(model,context);
        Map<String,Object> reply=new LinkedHashMap<>();
        reply.put("compile_messages",compileMessages);
        reply.put("model_name",model.getName());
        reply.put("model_namespace",model.getNamespace());
        reply.put("status",result.hasErrors()?"EVALUATION_ERROR":"OK");
        reply.put("has_errors",result.hasErrors());
        List<Map<String,Object>> messages=new ArrayList<>();
        for (DMNMessage m:result.getMessages()) {
            Map<String,Object> d=new LinkedHashMap<>();
            d.put("severity",m.getSeverity().toString());
            d.put("message",m.getMessage());
            d.put("source_id",m.getSourceId());
            messages.add(d);
        }
        reply.put("evaluation_messages",messages);
        Map<String,Object> decisions=new LinkedHashMap<>();
        for(DMNDecisionResult d:result.getDecisionResults()) {
            Map<String,Object> x=new LinkedHashMap<>();
            x.put("id",d.getDecisionId());
            x.put("status",d.getEvaluationStatus().toString());
            x.put("value",jsonSafe(d.getResult()));
            decisions.put(d.getDecisionName(),x);
        }
        reply.put("decisions",decisions);
        Map<String,Object> full=new LinkedHashMap<>();
        for(Map.Entry<String,Object> e:result.getContext().getAll().entrySet())full.put(e.getKey(),jsonSafe(e.getValue()));
        reply.put("full_context",full);
        return reply;
    }

    private static Map<String,String> readInputTypes(Path modelPath) throws Exception {
        DocumentBuilderFactory f=DocumentBuilderFactory.newInstance();
        f.setNamespaceAware(true);
        f.setFeature("http://apache.org/xml/features/disallow-doctype-decl",true);
        f.setFeature("http://xml.org/sax/features/external-general-entities",false);
        f.setFeature("http://xml.org/sax/features/external-parameter-entities",false);
        f.setFeature(XMLConstants.FEATURE_SECURE_PROCESSING,true);
        f.setXIncludeAware(false);
        f.setExpandEntityReferences(false);
        Document doc=f.newDocumentBuilder().parse(modelPath.toFile());
        NodeList ins=doc.getElementsByTagNameNS("*","inputData");
        Map<String,String> out=new HashMap<>();
        for(int i=0;i<ins.getLength();i++) {
            Element input=(Element)ins.item(i);
            String name=input.getAttribute("name");String type="";
            NodeList vars=input.getElementsByTagNameNS("*","variable");
            if(vars.getLength()>0) {
                Element v=(Element)vars.item(0);
                if(!v.getAttribute("name").isEmpty()) name=v.getAttribute("name");
                type=v.getAttribute("typeRef");
            }
            if(!name.isEmpty())out.put(name,type);
        }
        return out;
    }
    private static Object asFeelValue(JsonNode v,String typeRef) {
        if(v.isNull())return null;
        if(v.isTextual() && typeRef!=null) {
            String t=typeRef.replaceFirst("^.*:","");
            if("date".equals(t))return LocalDate.parse(v.textValue());
            if("date and time".equals(t))return OffsetDateTime.parse(v.textValue());
        }
        if(v.isTextual())return v.textValue();
        if(v.isBoolean())return v.booleanValue();
        if(v.isNumber())return v.decimalValue();
        if(v.isArray()) {List<Object> o=new ArrayList<>();for(JsonNode x:v)o.add(asFeelValue(x,null));return o;}
        if(v.isObject()){Map<String,Object> o=new LinkedHashMap<>();v.fields().forEachRemaining(e->o.put(e.getKey(),asFeelValue(e.getValue(),null)));return o;}
        throw new IllegalArgumentException("Unsupported JSON input type "+v.getNodeType());
    }
    private static Object jsonSafe(Object v) {
        if(v==null || v instanceof String || v instanceof Boolean || v instanceof Number)return v;
        if(v instanceof LocalDate || v instanceof LocalDateTime || v instanceof LocalTime || v instanceof ZonedDateTime || v instanceof OffsetDateTime || v instanceof Duration || v instanceof Period)return v.toString();
        if(v instanceof Map<?,?> m){Map<String,Object> o=new LinkedHashMap<>();for(Map.Entry<?,?> e:m.entrySet())o.put(String.valueOf(e.getKey()),jsonSafe(e.getValue()));return o;}
        if(v instanceof Collection<?> c){List<Object> o=new ArrayList<>();for(Object x:c)o.add(jsonSafe(x));return o;}
        return String.valueOf(v);
    }
}
